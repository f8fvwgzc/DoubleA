"""Token redaction (R34): known values and well-known secret shapes never reach events or logs."""

from app.utils.redact import MASK, Redactor, text

GH = "ghs_" + "A1b2C3d4E5f6G7h8I9j0K1l2M3n4"
OPENAI = "sk-proj-" + "abcdefghijklmnop1234"
JWT = "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiJhZ2VudCJ9.c2lnbmF0dXJlLXZhbHVl"


def test_known_values_are_masked():
    r = Redactor(["my-run-token-value-123"])
    r.add("mcp-key-0123456789", None, "short")
    out = r.text("run my-run-token-value-123 and mcp-key-0123456789 and short")
    assert "my-run-token" not in out and "mcp-key" not in out
    assert out.count(MASK) == 2 and out.endswith("short"), "values under 8 chars are not treated as secrets"


def test_patterns_catch_unknown_secrets():
    r = Redactor()
    for s in (GH, OPENAI, JWT, "github_pat_" + "x" * 30):
        assert MASK in r.text(f"leak: {s}") and s not in r.text(f"leak: {s}")


def test_headers_and_urls_keep_their_shape():
    r = Redactor()
    assert r.text("Authorization: Bearer abcdefghijklmnopqrstuvwxyz") == f"Authorization: Bearer {MASK}"
    url = f"https://x-access-token:{GH}@github.com/acme/web.git"
    assert r.text(url) == f"https://x-access-token:{MASK}@github.com/acme/web.git"


def test_private_keys():
    pem = "-----BEGIN RSA PRIVATE KEY-----\nMIIabc\n-----END RSA PRIVATE KEY-----"
    assert Redactor().text(f"key:\n{pem}\nend") == f"key:\n{MASK}\nend"


def test_nested_values():
    r = Redactor(["secret-value-xyz"])
    got = r.value({"a": ["ok", {"b": "secret-value-xyz"}], "secret-value-xyz": 1, "n": 3})
    assert got == {"a": ["ok", {"b": MASK}], MASK: 1, "n": 3}


def test_openai_masked_echo_in_errors_is_hidden():
    # OpenAI's 401 text repeats a masked key: prefix + last 4 characters
    err = "oce: 401 Incorrect API key provided: sk-proj-*********************a1b2. You can find your API key"
    out = text(err)
    assert "a1b2" not in out and "sk-proj-" not in out and MASK in out
