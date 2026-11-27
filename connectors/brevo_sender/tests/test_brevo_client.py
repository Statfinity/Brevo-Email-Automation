"""Tests for the Brevo HTTP client.

Uses fakes for urllib.request.urlopen and time.sleep so there is no network
and no real waiting.
"""

from __future__ import annotations

import io
import json
import urllib.error
from typing import Any

import pytest

from brevo_sender.brevo_client import (
    BREVO_BASE_URL,
    MAX_ATTEMPTS,
    BrevoClient,
    BrevoError,
    SendResult,
)


# -- Test doubles ------------------------------------------------------------

class _FakeResponse:
    def __init__(self, status: int, body: dict | str):
        self.status = status
        self._raw = json.dumps(body).encode("utf-8") if isinstance(body, dict) else body.encode("utf-8")

    def read(self) -> bytes:
        return self._raw

    def __enter__(self): return self
    def __exit__(self, *a): return False


class FakeBrevo:
    """Scripted urlopen: returns the next queued response, records each call."""

    def __init__(self, responses: list[Any]) -> None:
        self.responses = list(responses)
        self.requests: list[dict] = []

    def __call__(self, req, timeout: int) -> _FakeResponse:
        self.requests.append({
            "url": req.full_url,
            "method": req.get_method(),
            "headers": dict(req.headers),
            "body": json.loads(req.data.decode("utf-8")) if req.data else None,
        })
        if not self.responses:
            raise AssertionError("FakeBrevo got more calls than queued responses")
        r = self.responses.pop(0)
        if isinstance(r, Exception):
            raise r
        return r


def _ok(message_id: str = "msg-123") -> _FakeResponse:
    return _FakeResponse(201, {"messageId": message_id})


def _http_error(code: int, body: dict | str) -> urllib.error.HTTPError:
    raw = json.dumps(body).encode("utf-8") if isinstance(body, dict) else body.encode("utf-8")
    err = urllib.error.HTTPError(
        url="https://api.brevo.com/v3/smtp/email",
        code=code, msg="err",
        hdrs=None, fp=io.BytesIO(raw),
    )
    return err


# -- Minimum call args -------------------------------------------------------

def _send_kwargs(**overrides) -> dict:
    base = dict(
        template_id=1,
        to_email="alice@test.local",
        params={"Contract_Number": "TEST-0001"},
        tags=["nima", "test"],
        idempotency_key="idem-abc",
        sender_email="marketing@dannythomaspartyrentals.com",
        sender_name="Danny Thomas Party Rentals",
    )
    base.update(overrides)
    return base


# -- Construction ------------------------------------------------------------

def test_requires_api_key():
    with pytest.raises(BrevoError, match="api_key"):
        BrevoClient("")


# -- Happy path --------------------------------------------------------------

def test_send_success_201():
    fake = FakeBrevo([_ok("msg-xyz")])
    sleeps: list[float] = []
    client = BrevoClient("xkeysib-test", _urlopen=fake, _sleep=sleeps.append)

    result = client.send(**_send_kwargs())

    assert result == SendResult(status=201, message_id="msg-xyz",
                                error=None, attempts=1, sandbox=False)
    assert len(fake.requests) == 1
    assert sleeps == []  # no retry, no sleep


def test_send_builds_the_right_request_body():
    fake = FakeBrevo([_ok()])
    client = BrevoClient("xkeysib-test", _urlopen=fake, _sleep=lambda s: None)

    client.send(**_send_kwargs(
        reply_to_email="info@dannythomaspartyrentals.com",
        reply_to_name="DT Info",
    ))

    req = fake.requests[0]
    assert req["url"] == f"{BREVO_BASE_URL}/smtp/email"
    assert req["method"] == "POST"
    # urllib lowercases header keys
    assert req["headers"]["Api-key"] == "xkeysib-test"
    assert req["headers"]["Content-type"] == "application/json"

    body = req["body"]
    assert body["templateId"] == 1
    assert body["to"] == [{"email": "alice@test.local"}]
    assert body["params"] == {"Contract_Number": "TEST-0001"}
    assert body["tags"] == ["nima", "test"]
    assert body["sender"] == {
        "email": "marketing@dannythomaspartyrentals.com",
        "name": "Danny Thomas Party Rentals",
    }
    assert body["replyTo"] == {
        "email": "info@dannythomaspartyrentals.com",
        "name":  "DT Info",
    }
    # Idempotency key goes inside headers object per Brevo docs
    assert body["headers"] == {"idempotencyKey": "idem-abc"}


def test_sandbox_sets_header():
    fake = FakeBrevo([_ok()])
    client = BrevoClient("xkeysib-test", _urlopen=fake, _sleep=lambda s: None)

    result = client.send(**_send_kwargs(sandbox=True))

    assert result.sandbox is True
    body = fake.requests[0]["body"]
    assert body["headers"] == {
        "idempotencyKey": "idem-abc",
        "X-Sib-Sandbox": "drop",
    }


def test_reply_to_omitted_when_not_passed():
    fake = FakeBrevo([_ok()])
    client = BrevoClient("xkeysib-test", _urlopen=fake, _sleep=lambda s: None)

    client.send(**_send_kwargs())

    assert "replyTo" not in fake.requests[0]["body"]


# -- Retries -----------------------------------------------------------------

def test_retries_on_429_then_succeeds():
    fake = FakeBrevo([
        _http_error(429, {"code": "rate_limited", "message": "slow down"}),
        _ok("msg-after-retry"),
    ])
    sleeps: list[float] = []
    client = BrevoClient("xkeysib-test", _urlopen=fake, _sleep=sleeps.append)

    result = client.send(**_send_kwargs())

    assert result.status == 201
    assert result.message_id == "msg-after-retry"
    assert result.attempts == 2
    assert sleeps == [1.0]


def test_retries_on_500_then_succeeds():
    fake = FakeBrevo([
        _http_error(503, {"message": "upstream unavailable"}),
        _ok(),
    ])
    client = BrevoClient("xkeysib-test", _urlopen=fake, _sleep=lambda s: None)

    result = client.send(**_send_kwargs())

    assert result.status == 201
    assert result.attempts == 2


def test_gives_up_after_max_attempts():
    fake = FakeBrevo([
        _http_error(500, {"message": "boom"}),
        _http_error(500, {"message": "boom"}),
        _http_error(500, {"message": "boom"}),
    ])
    sleeps: list[float] = []
    client = BrevoClient("xkeysib-test", _urlopen=fake, _sleep=sleeps.append)

    result = client.send(**_send_kwargs())

    assert result.status == 500
    assert result.message_id is None
    assert result.error and "HTTP 500" in result.error
    assert result.attempts == MAX_ATTEMPTS
    assert sleeps == [1.0, 2.0]


def test_does_not_retry_on_400():
    # 400 = client error (bad params, duplicate idempotency). Don't retry.
    fake = FakeBrevo([_http_error(400, {"code": "duplicate_parameter"})])
    client = BrevoClient("xkeysib-test", _urlopen=fake, _sleep=lambda s: None)

    result = client.send(**_send_kwargs())

    assert result.status == 400
    assert result.attempts == 1


def test_retries_on_transport_error():
    fake = FakeBrevo([
        TimeoutError("read timeout"),
        _ok(),
    ])
    client = BrevoClient("xkeysib-test", _urlopen=fake, _sleep=lambda s: None)

    result = client.send(**_send_kwargs())

    assert result.status == 201
    assert result.attempts == 2


# -- Guards ------------------------------------------------------------------

@pytest.mark.parametrize("kwargs", [
    {"to_email": ""},
    {"sender_email": ""},
    {"idempotency_key": ""},
])
def test_missing_required_arg_raises(kwargs):
    client = BrevoClient("xkeysib-test",
                         _urlopen=FakeBrevo([]), _sleep=lambda s: None)
    with pytest.raises(BrevoError):
        client.send(**_send_kwargs(**kwargs))


# -- send_html --------------------------------------------------------------

def _send_html_kwargs(**overrides) -> dict:
    base = dict(
        subject="[brevo-sender] failures in reminders run 20261127T160500Z",
        html="<html><body><table><tr><td>fail</td></tr></table></body></html>",
        to_email="dev@statfinity.local",
        tags=["nima", "exception-report"],
        idempotency_key="exc-idem-1",
        sender_email="marketing@dannythomaspartyrentals.com",
        sender_name="Danny Thomas Party Rentals",
    )
    base.update(overrides)
    return base


def test_send_html_success():
    fake = FakeBrevo([_ok("msg-exc")])
    client = BrevoClient("xkeysib-test", _urlopen=fake, _sleep=lambda s: None)

    result = client.send_html(**_send_html_kwargs())

    assert result.status == 201
    assert result.message_id == "msg-exc"


def test_send_html_builds_body_with_subject_and_html():
    fake = FakeBrevo([_ok()])
    client = BrevoClient("xkeysib-test", _urlopen=fake, _sleep=lambda s: None)

    client.send_html(**_send_html_kwargs(reply_to_email="info@dannythomaspartyrentals.com"))

    body = fake.requests[0]["body"]
    assert "templateId" not in body
    assert body["subject"] == "[brevo-sender] failures in reminders run 20261127T160500Z"
    assert "<table>" in body["htmlContent"]
    assert body["to"] == [{"email": "dev@statfinity.local"}]
    assert body["replyTo"] == {"email": "info@dannythomaspartyrentals.com"}
    assert body["headers"] == {"idempotencyKey": "exc-idem-1"}


@pytest.mark.parametrize("kwargs", [
    {"subject": ""},
    {"to_email": ""},
    {"sender_email": ""},
    {"idempotency_key": ""},
])
def test_send_html_missing_required_arg_raises(kwargs):
    client = BrevoClient("xkeysib-test",
                         _urlopen=FakeBrevo([]), _sleep=lambda s: None)
    with pytest.raises(BrevoError):
        client.send_html(**_send_html_kwargs(**kwargs))
