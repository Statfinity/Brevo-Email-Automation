"""Tests for the exception report email module."""

from __future__ import annotations

from datetime import datetime, timezone

import pytest

from brevo_sender.brevo_client import SendResult
from brevo_sender.config import load_config
from brevo_sender.exceptions_report import (
    build_html_report,
    failures_to_report,
    send_exception_report,
)
from brevo_sender.send_log import LogRow


# -- Fixtures ----------------------------------------------------------------

FIXED_NOW = datetime(2026, 11, 27, 16, 5, 0, tzinfo=timezone.utc)
RUN_ID = "20261127T160500Z"


def _row(**overrides) -> LogRow:
    base = dict(
        send_key="REMINDER|R-001|2026-11-28|DELIVERY",
        flow="reminders",
        contract_no="R-001",
        step="DELIVERY",
        template_id=1,
        recipient_email="alice@test.local",
        status="SENT",
        skip_reason=None,
        brevo_message_id="msg-1",
        run_id=RUN_ID,
        logged_at=FIXED_NOW,
    )
    base.update(overrides)
    return LogRow(**base)


def _cfg(exception_recipient="dev@statfinity.local", **overrides):
    base = {
        "BREVO_API_KEY": "xkeysib-test",
        "FLOW": "reminders",
        "EXCEPTION_RECIPIENT": exception_recipient,
    }
    base.update(overrides)
    return load_config(overrides=base)


class FakeBrevoClient:
    def __init__(self):
        self.html_calls: list[dict] = []

    def send_html(self, **kwargs):
        self.html_calls.append(kwargs)
        return SendResult(status=201, message_id="msg-exception", error=None, attempts=1)


# -- failures_to_report ------------------------------------------------------

def test_failures_to_report_filters_correctly():
    rows = [
        _row(status="SENT"),                                # not reported
        _row(status="FAILED", skip_reason="HTTP 500"),      # reported
        _row(status="SKIPPED", skip_reason="dry_run"),      # not reported
        _row(status="SKIPPED", skip_reason="no_email"),     # reported
        _row(status="SKIPPED", skip_reason="invalid_email"),# reported
        _row(status="SKIPPED", skip_reason="unreadable_eta: HELP SET-UP"),  # reported
        _row(status="SKIPPED", skip_reason="max_retries_exceeded"),  # reported
    ]
    reported = failures_to_report(rows)
    assert len(reported) == 5
    assert all(r.status in ("FAILED", "SKIPPED") for r in reported)
    assert all((r.skip_reason or "") != "dry_run" for r in reported)


def test_failures_to_report_empty_input():
    assert failures_to_report([]) == []


def test_failures_to_report_only_sent_rows_returns_empty():
    rows = [_row(status="SENT"), _row(status="PENDING")]
    assert failures_to_report(rows) == []


# -- build_html_report -------------------------------------------------------

def test_build_html_report_contains_run_id_and_flow():
    rows = [_row(status="FAILED", skip_reason="HTTP 500")]
    html = build_html_report(rows, run_id=RUN_ID, flow="reminders")
    assert RUN_ID in html
    assert "reminders" in html
    assert "HTTP 500" in html
    assert "R-001" in html


def test_build_html_report_escapes_user_data():
    # A hostile skip reason shouldn't break the table
    rows = [_row(status="SKIPPED", skip_reason="<script>alert(1)</script>")]
    html = build_html_report(rows, run_id=RUN_ID, flow="reminders")
    assert "<script>alert(1)</script>" not in html
    assert "&lt;script&gt;" in html


def test_build_html_report_handles_missing_fields():
    rows = [_row(status="SKIPPED", skip_reason="no_email",
                 contract_no=None, step=None, recipient_email=None)]
    html = build_html_report(rows, run_id=RUN_ID, flow="quotes")
    # Should render without KeyErrors, missing fields replaced with "-"
    assert "<td>-</td>" in html


# -- send_exception_report ---------------------------------------------------

def test_send_report_skipped_when_no_failures():
    cfg = _cfg()
    brevo = FakeBrevoClient()
    rows = [_row(status="SENT")]
    result = send_exception_report(
        config=cfg, brevo_client=brevo, log_rows=rows,
        run_id=RUN_ID, flow="reminders",
    )
    assert result is None
    assert brevo.html_calls == []


def test_send_report_skipped_when_no_recipient_configured():
    cfg = _cfg(exception_recipient=None)   # EXCEPTION_RECIPIENT not set
    brevo = FakeBrevoClient()
    rows = [_row(status="FAILED", skip_reason="HTTP 500")]
    result = send_exception_report(
        config=cfg, brevo_client=brevo, log_rows=rows,
        run_id=RUN_ID, flow="reminders",
    )
    assert result is None
    assert brevo.html_calls == []


def test_send_report_sends_when_failures_and_recipient_present():
    cfg = _cfg()
    brevo = FakeBrevoClient()
    rows = [_row(status="FAILED", skip_reason="HTTP 500"),
            _row(status="SKIPPED", skip_reason="no_email")]
    result = send_exception_report(
        config=cfg, brevo_client=brevo, log_rows=rows,
        run_id=RUN_ID, flow="reminders",
    )
    assert result is not None and result.status == 201
    assert len(brevo.html_calls) == 1
    call = brevo.html_calls[0]
    assert call["to_email"] == "dev@statfinity.local"
    assert "reminders" in call["subject"]
    assert RUN_ID in call["subject"]
    assert "exception-report" in call["tags"]


def test_send_report_idempotency_key_derived_from_run_id_and_flow():
    cfg = _cfg()
    brevo = FakeBrevoClient()
    rows = [_row(status="FAILED", skip_reason="HTTP 500")]
    send_exception_report(config=cfg, brevo_client=brevo, log_rows=rows,
                          run_id=RUN_ID, flow="reminders")
    # Calling again with the same inputs produces the same key (Brevo would
    # reject the duplicate inside its 15-min window).
    brevo.html_calls.clear()
    send_exception_report(config=cfg, brevo_client=brevo, log_rows=rows,
                          run_id=RUN_ID, flow="reminders")
    import uuid
    expected = str(uuid.uuid5(uuid.NAMESPACE_URL, f"EXCEPTION|{RUN_ID}|reminders"))
    assert brevo.html_calls[0]["idempotency_key"] == expected
