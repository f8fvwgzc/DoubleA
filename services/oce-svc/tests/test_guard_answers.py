"""What authz-svc is told and answers (features/authz.py), and what a service's answer shows (features/service_tools.py)."""

import json
from types import SimpleNamespace as NS

import pytest
from app.features import authz
from app.features.service_tools import MAX_ANSWER, answer
from app.utils.redact import MASK, Redactor

SECRET = "s3cret/key-0123456789"


@pytest.mark.parametrize(
    ("body", "want"),
    [
        ({"decision": True}, ("allow", "")),
        ({"decision": False, "context": {"reason": "no"}}, ("deny", "no")),
        ({"decision": False, "context": {"ask": True, "reason": "large"}}, ("ask", "large")),  # T26
        ({"decision": False, "context": {"ask": "true"}}, ("deny", "")),
        ({"decision": True, "context": {"ask": True}}, ("allow", "")),
        ({"decision": "deny", "context": {"ask": True}}, ("deny", "")),
        ({"decision": "ask", "reason": "large"}, ("ask", "large")),
        ({"decision": False, "context": ["ask"]}, ("deny", "")),
        ({"decision": 0}, None),
        ([False], None),
    ],
)
def test_the_answer_of_the_authz_svc(body, want):
    assert authz.parse(200, body) == want and authz.parse(500, body) is None


def said(text: str, status: int = 200) -> dict:
    return answer(NS(text=text, status_code=status), Redactor([SECRET]))


def test_a_secret_is_cut_out_of_every_answer():
    """T28: JSON may write `/` as `\\/`, or any letter as `\\u0073`."""
    escaped = '{"key": "s3cret\\/key-0123456789", "\\u0073\\u0033cret/key-0123456789": [1]}'
    assert said(escaped) == {"status": 200, "data": {"key": MASK, MASK: [1]}}
    assert said(f"not json {SECRET}") == {"status": 200, "data": f"not json {MASK}"}
    assert SECRET not in json.dumps(said(json.dumps({"rows": [SECRET] * 5000})))
    number = answer(NS(text='{"pin": 4711471147}', status_code=200), Redactor(["4711471147"]))
    assert "4711471147" not in json.dumps(number)


def test_an_answer_is_cut_and_an_error_is_one():
    assert said('{"a": [1, "ü"]}') == {"status": 200, "data": {"a": [1, "ü"]}}
    long = said(json.dumps(["x" * 100] * (MAX_ANSWER // 50)))["data"]
    assert long.endswith("(cut)") and len(long) < MAX_ANSWER + 20
    assert said('{"a": 1}', 404) == {"error": "the service answered 404", "status": 404, "data": {"a": 1}}
