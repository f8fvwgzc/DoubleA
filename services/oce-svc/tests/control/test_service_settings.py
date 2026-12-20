"""Service adapters: what is checked when one is saved or removed."""

import json

from .test_services import SECRET, TOOLS, Site, adapter, op, shop
from .test_services import ns as ns  # the fixtures
from .test_services import site as site


def test_a_stored_secret_never_moves_to_another_address(service, site, ns):  # noqa: F811
    with Site(shop) as other:
        got = adapter(service, ns, "shop", other.url, 422, secret=None)
        assert (
            got["error"]["code"] == "invalid_request" and "send the secret again" in got["error"]["message"]
        )
        assert not other.got
    assert service.call("GET", f"/namespaces/{ns}/services/shop")["base_url"] == f"{site.url}/api"


def test_a_bad_adapter_is_refused_when_it_is_saved(service, site, ns):  # noqa: F811
    tool = TOOLS[-3]
    for wrong, why in (
        ({"base_url": "http://169.254.169.254/latest"}, "OCE_EGRESS_ALLOW_HOSTS"),
        ({"base_url": "https://10.0.0.1/api"}, "not a public address"),
        ({"base_url": "ftp://127.0.0.1/x"}, "https://"),
        ({"base_url": "https://me:pw@127.0.0.1/x"}, "user name or password"),
        ({"base_url": f"{site.url}/api?x=1"}, "?query"),
        ({"auth": {"type": "header"}}, "header"),
        ({"auth": {"type": "header", "header": "Host"}}, "header"),
        ({"auth": {"type": "bearer", "header": "X-Key"}}, "header"),
        ({"auth": {"type": "bearer"}, "secret": None}, "secret"),
        ({"tools": []}, "tools"),
        ({"tools": [tool, tool]}, "same name"),
        ({"tools": [tool | {"name": "Bad Name"}]}, "name"),
        ({"tools": [tool | {"path": "/a/../b"}]}, "'..'"),
        ({"tools": [tool | {"path": "/a/{id}"}]}, "id"),
        ({"tools": [tool | {"path": "/a?b=1"}]}, "pattern"),
        ({"tools": [tool | {"params": {"type": "array"}}]}, "object"),
        ({"tools": [op("x", "GET", "/x", ["ghost"])]}, "required"),
        ({"timeout": 5}, "timeout"),
    ):  # fmt: skip
        e = adapter(service, ns, "wrong", site.url, 422, **wrong)["error"]
        assert e["code"] == "invalid_request" and why in e["message"] + json.dumps(e["details"]), (wrong, e)
        assert SECRET not in json.dumps(e)
    for key in ("Shop", "a", "a__b", "x" * 30):
        adapter(service, ns, key, site.url, 422)
    service.call("GET", f"/namespaces/{ns}/services/wrong", want=404)
    e = service.call(
        "PUT", f"/namespaces/{ns}/agents/odd", {"name": "Odd", "tools": ["shop.ghost", "ghost.*"]}, 422
    )["error"]
    assert e["details"] == {"tools": ["shop.ghost", "ghost.*"]}


def test_an_error_names_the_wrong_field(service, site, ns):  # noqa: F811
    e = adapter(service, ns, "wrong", site.url, 422, tools=[TOOLS[0] | {"path": "no-slash"}])["error"]
    assert e["details"][0]["field"] == "tools.0.path"


def test_a_service_in_use_stays_until_no_agent_names_it(service, site):  # noqa: F811
    ns = service.space()
    adapter(service, ns, "shop", site.url)
    service.agent(ns, tools=["shop.find"])
    e = service.call("DELETE", f"/namespaces/{ns}/services/shop", want=409)["error"]
    assert e["code"] == "conflict" and e["details"] == {"agents": ["coder"]}
    service.agent(ns, tools=[])
    service.call("DELETE", f"/namespaces/{ns}/services/shop", want=204)
    assert service.call("GET", f"/namespaces/{ns}/services")["items"] == []
