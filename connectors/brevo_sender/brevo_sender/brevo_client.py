"""Thin HTTP wrapper around Brevo's transactional email endpoint.

Only POST /smtp/email is permitted. Retries 429 and 5xx up to 3 times with
backoff; everything else returns on the first response.

The client does NOT enforce TEST_RECIPIENT — main.py applies that guard
before calling .send(), so this stays a pure Brevo wrapper.
"""

from __future__ import annotations

import json
import time
import urllib.error
import urllib.request
from dataclasses import dataclass


BREVO_BASE_URL = "https://api.brevo.com/v3"
SEND_PATH = "/smtp/email"

MAX_ATTEMPTS = 3
BACKOFF_SECONDS = (1.0, 2.0)  # between attempts 1->2 and 2->3


@dataclass(frozen=True)
class SendResult:
    status: int | None             # HTTP status code, or None on transport error
    message_id: str | None
    error: str | None
    attempts: int                  # how many HTTP requests were made
    sandbox: bool = False          # True if the sandbox header was set


class BrevoError(RuntimeError):
    """Raised for programming errors (bad endpoint, missing args). Not for API errors."""


class BrevoClient:
    def __init__(
        self,
        api_key: str,
        *,
        base_url: str = BREVO_BASE_URL,
        _urlopen=urllib.request.urlopen,
        _sleep=time.sleep,
    ) -> None:
        if not api_key:
            raise BrevoError("api_key is required")
        self._api_key = api_key
        self._base_url = base_url.rstrip("/")
        self._urlopen = _urlopen   # overrideable for tests
        self._sleep = _sleep

    def send(
        self,
        *,
        template_id: int,
        to_email: str,
        params: dict[str, object],
        tags: list[str],
        idempotency_key: str,
        sender_email: str,
        sender_name: str,
        reply_to_email: str | None = None,
        reply_to_name: str | None = None,
        sandbox: bool = False,
    ) -> SendResult:
        """Send one transactional email via Brevo.

        - `idempotency_key`: Brevo remembers the key for ~15 minutes; a repeat
          within that window returns a duplicate_parameter error. send_log is
          the main duplicate guard across runs.
        - `sandbox=True` adds the X-Sib-Sandbox: drop header; Brevo accepts the
          request and returns a messageId but drops the email.
        """
        if not to_email:
            raise BrevoError("to_email is required")
        if not sender_email:
            raise BrevoError("sender_email is required")
        if not idempotency_key:
            raise BrevoError("idempotency_key is required")

        headers_block: dict[str, str] = {"idempotencyKey": idempotency_key}
        if sandbox:
            headers_block["X-Sib-Sandbox"] = "drop"

        body: dict[str, object] = {
            "templateId": template_id,
            "to": [{"email": to_email}],
            "params": params,
            "tags": tags,
            "sender": {"email": sender_email, "name": sender_name},
            "headers": headers_block,
        }
        if reply_to_email:
            reply_to: dict[str, str] = {"email": reply_to_email}
            if reply_to_name:
                reply_to["name"] = reply_to_name
            body["replyTo"] = reply_to

        return self._post_with_retry(SEND_PATH, body, sandbox=sandbox)

    def send_html(
        self,
        *,
        subject: str,
        html: str,
        to_email: str,
        tags: list[str],
        idempotency_key: str,
        sender_email: str,
        sender_name: str,
        reply_to_email: str | None = None,
        sandbox: bool = False,
    ) -> SendResult:
        """Send an inline-HTML email (no template). Used for the exception report."""
        if not to_email:
            raise BrevoError("to_email is required")
        if not sender_email:
            raise BrevoError("sender_email is required")
        if not idempotency_key:
            raise BrevoError("idempotency_key is required")
        if not subject:
            raise BrevoError("subject is required")

        headers_block: dict[str, str] = {"idempotencyKey": idempotency_key}
        if sandbox:
            headers_block["X-Sib-Sandbox"] = "drop"

        body: dict[str, object] = {
            "subject": subject,
            "htmlContent": html,
            "to": [{"email": to_email}],
            "tags": tags,
            "sender": {"email": sender_email, "name": sender_name},
            "headers": headers_block,
        }
        if reply_to_email:
            body["replyTo"] = {"email": reply_to_email}

        return self._post_with_retry(SEND_PATH, body, sandbox=sandbox)

    # -- HTTP --------------------------------------------------------------

    def _post_with_retry(self, path: str, body: dict, *, sandbox: bool) -> SendResult:
        if path != SEND_PATH:
            raise BrevoError(f"Refusing POST {path}: only {SEND_PATH} is allowed.")

        last_status: int | None = None
        last_error: str | None = None
        last_message_id: str | None = None

        for attempt in range(1, MAX_ATTEMPTS + 1):
            status, resp_body, error = self._post_once(path, body)
            last_status, last_error = status, error
            last_message_id = (
                resp_body.get("messageId")
                if isinstance(resp_body, dict) else None
            )

            if status is not None and 200 <= status < 300:
                return SendResult(
                    status=status, message_id=last_message_id,
                    error=None, attempts=attempt, sandbox=sandbox,
                )

            retryable = status == 429 or (status is not None and 500 <= status < 600) or status is None
            if not retryable or attempt >= MAX_ATTEMPTS:
                return SendResult(
                    status=last_status, message_id=last_message_id,
                    error=last_error or _error_from(resp_body) or f"HTTP {status}",
                    attempts=attempt, sandbox=sandbox,
                )

            self._sleep(BACKOFF_SECONDS[attempt - 1])

        # Unreachable, but satisfies the type checker.
        return SendResult(
            status=last_status, message_id=last_message_id,
            error=last_error or "exhausted retries",
            attempts=MAX_ATTEMPTS, sandbox=sandbox,
        )

    def _post_once(self, path: str, body: dict) -> tuple[int | None, object, str | None]:
        req = urllib.request.Request(
            self._base_url + path,
            method="POST",
            data=json.dumps(body).encode("utf-8"),
            headers={
                "api-key": self._api_key,
                "accept": "application/json",
                "content-type": "application/json",
            },
        )
        try:
            with self._urlopen(req, timeout=30) as resp:
                raw = resp.read().decode("utf-8") or "{}"
                return resp.status, json.loads(raw), None
        except urllib.error.HTTPError as e:
            raw = e.read().decode("utf-8", errors="replace")
            try:
                parsed = json.loads(raw)
            except json.JSONDecodeError:
                parsed = {"raw": raw[:500]}
            return e.code, parsed, f"HTTP {e.code}"
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as e:
            return None, None, f"{type(e).__name__}: {e}"


def _error_from(body: object) -> str | None:
    if isinstance(body, dict):
        return body.get("message") or body.get("code")
    return None
