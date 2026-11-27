"""Tests for main.py orchestration.

Uses fake Brevo, BigQuery and log_writer. No network, no real BigQuery.
"""

from __future__ import annotations

from datetime import date, datetime, timezone

import polars as pl
import pytest

from types import SimpleNamespace
from unittest.mock import patch

from brevo_sender.brevo_client import SendResult
from brevo_sender.config import load_config
from brevo_sender.main import (
    RunSummary,
    build_quote_params,
    build_reminder_params,
    handle_request,
    handle_retry_request,
    pick_actual_recipient,
    pick_template_id,
    process_row,
    run,
    sender_block,
)
from brevo_sender.send_log import LogRow


FIXED_NOW = datetime(2026, 11, 24, 14, 30, 22, tzinfo=timezone.utc)
RUN_ID = "20261124T143022Z"


def _cfg(**overrides):
    base = {"BREVO_API_KEY": "xkeysib-test", "FLOW": "reminders"}
    base.update(overrides)
    return load_config(overrides=base)


# -- FakeBrevoClient ---------------------------------------------------------

class FakeBrevoClient:
    def __init__(self, result: SendResult):
        self._result = result
        self.calls: list[dict] = []

    def send(self, **kwargs):
        self.calls.append(kwargs)
        return self._result


def _ok_result(message_id: str = "msg-1") -> SendResult:
    return SendResult(status=201, message_id=message_id, error=None, attempts=1)


def _fail_result() -> SendResult:
    return SendResult(status=500, message_id=None, error="HTTP 500: boom", attempts=3)


class FakeWriter:
    def __init__(self):
        self.rows: list[LogRow] = []

    def append(self, rows: list[LogRow]) -> None:
        self.rows.extend(rows)


class FakeBQClient:
    def __init__(self, df: pl.DataFrame):
        self._df = df

    def query(self, sql: str):
        df = self._df
        class _Job:
            def to_arrow(self_inner):
                return df.to_arrow()
        return _Job()


# -- Fixtures: rows ---------------------------------------------------------

def reminder_row(**overrides) -> dict:
    base = {
        "send_key": "REMINDER|R-001|2026-11-25|DELIVERY",
        "contract_no": "R-001",
        "step": "DELIVERY",
        "send_date": date(2026, 11, 25),
        "window_code": "8-12",
        "eta_raw": "8:00am-12:00pm",
        "recipient_email": "alice@test.local",
        "customer_name": "ACME CORP",
    }
    base.update(overrides)
    return base


def quote_row(**overrides) -> dict:
    base = {
        "send_key": "QUOTE|Q-001|D3",
        "contract_no": "Q-001",
        "step": "D3",
        "send_date": date(2026, 11, 24),
        "created_date": date(2026, 11, 19),
        "event_date": date(2026, 12, 15),
        "recipient_email": "dan@test.local",
        "OrderedBy": "Dan Example",
        "Contact": "Dan Example",
        "sales_rep_name": "Katie",
    }
    base.update(overrides)
    return base


# -- Pure helpers -----------------------------------------------------------

def test_pick_template_id_reminders():
    tmap = {"DELIVERY": 1, "PICKUP": 2}
    assert pick_template_id("reminders", "DELIVERY", tmap) == 1
    assert pick_template_id("reminders", "PICKUP", tmap) == 2
    assert pick_template_id("reminders", "UNKNOWN", tmap) is None
    assert pick_template_id("reminders", None, tmap) is None


def test_pick_template_id_quotes():
    tmap = {"QUOTE:D3": 3, "QUOTE:D7": 4, "QUOTE:D14": 5, "QUOTE:D30": 6}
    assert pick_template_id("quotes", "D3", tmap) == 3
    assert pick_template_id("quotes", "D30", tmap) == 6
    assert pick_template_id("quotes", "D5", tmap) is None


def test_build_reminder_params_delivery_window():
    params = build_reminder_params(reminder_row())
    assert params == {
        "Contract_Number": "R-001",
        "Delivery_Date": "Wednesday, November 25",
        "ETA": "8am – 12pm",
        "IsExact": False,
    }


def test_build_reminder_params_pickup_exact():
    params = build_reminder_params(reminder_row(
        step="PICKUP", window_code="EXACT", eta_raw="@9:00AM",
    ))
    assert params["Pickup_Date"] == "Wednesday, November 25"
    assert "Delivery_Date" not in params
    assert params["ETA"] == "9am"
    assert params["IsExact"] is True


def test_build_quote_params_active_rep():
    params, rep = build_quote_params(quote_row(sales_rep_name="Katie"))
    assert params == {
        "FirstName": "Dan",
        "QuoteNumber": "Q-001",
        "EventDate": "Tuesday, December 15",
        "SalespersonName": "Katie",
        "SalespersonEmail": "katie@dannythomaspartyrentals.com",
    }
    assert rep.display_name == "Katie – Danny Thomas Party Rentals"
    assert rep.reply_to == "katie@dannythomaspartyrentals.com"


def test_build_quote_params_no_rep_falls_back():
    params, rep = build_quote_params(quote_row(sales_rep_name=None, OrderedBy=None, Contact=None))
    assert params["FirstName"] == "there"
    assert params["SalespersonName"] == ""
    assert params["SalespersonEmail"] == "info@dannythomaspartyrentals.com"
    assert rep.display_name == "Danny Thomas Party Rentals"


def test_pick_actual_recipient_uses_test_inbox_when_set():
    cfg = _cfg(TEST_RECIPIENT="alice@team.com, bob@team.com")
    assert pick_actual_recipient(cfg, "real.customer@example.com") == "alice@team.com"


def test_pick_actual_recipient_passes_through_when_no_test_recipients():
    cfg = _cfg()  # TEST_RECIPIENT is empty (and dry_run defaults true, so load_config allows)
    assert pick_actual_recipient(cfg, "real.customer@example.com") == "real.customer@example.com"


def test_sender_block_reminders():
    cfg = _cfg()
    sender_email, sender_name, reply_to = sender_block("reminders", None, cfg)
    assert sender_email == "marketing@dannythomaspartyrentals.com"
    assert sender_name == "Danny Thomas Party Rentals"
    assert reply_to == "info@dannythomaspartyrentals.com"


def test_sender_block_quotes_with_active_rep():
    cfg = _cfg(FLOW="quotes")
    _, rep = build_quote_params(quote_row(sales_rep_name="Nima"))
    sender_email, sender_name, reply_to = sender_block("quotes", rep, cfg)
    assert sender_email == "info@dannythomaspartyrentals.com"
    assert sender_name == "Nima – Danny Thomas Party Rentals"
    assert reply_to == "nima@dannythomaspartyrentals.com"


# -- process_row scenarios --------------------------------------------------

def _process(row, *, cfg=None, brevo=None, sandbox=False):
    cfg = cfg or _cfg(TEST_RECIPIENT="dev@statfinity.local")
    brevo = brevo or FakeBrevoClient(_ok_result())
    return process_row(
        row, config=cfg, brevo_client=brevo,
        run_id=RUN_ID, sandbox=sandbox, now=FIXED_NOW,
    )


def test_process_row_unknown_step_skips_no_template():
    rows = _process(reminder_row(step="UNKNOWN"))
    assert len(rows) == 1 and rows[0].status == "SKIPPED"
    assert rows[0].skip_reason == "no_template"
    assert rows[0].template_id is None


def test_process_row_missing_email_skips_no_email():
    rows = _process(reminder_row(recipient_email=""))
    assert len(rows) == 1 and rows[0].skip_reason == "no_email"


def test_process_row_invalid_email_skips_invalid_email():
    rows = _process(reminder_row(recipient_email="info@@dannythomaspartyrentals.com"))
    assert len(rows) == 1 and rows[0].skip_reason == "invalid_email"


def test_process_row_unreadable_eta_skips():
    rows = _process(reminder_row(window_code="UNKNOWN", eta_raw="HELP SET-UP"))
    assert len(rows) == 1 and rows[0].skip_reason.startswith("unreadable_eta")


def test_process_row_dry_run_skips_before_brevo_call():
    cfg = _cfg(TEST_RECIPIENT="dev@statfinity.local", DRY_RUN="true")
    brevo = FakeBrevoClient(_ok_result())

    rows = _process(reminder_row(), cfg=cfg, brevo=brevo)

    assert len(rows) == 1 and rows[0].skip_reason == "dry_run"
    assert brevo.calls == []   # no Brevo call made


def test_process_row_sends_and_logs_pending_then_sent():
    cfg = _cfg(TEST_RECIPIENT="dev@statfinity.local", DRY_RUN="false")
    brevo = FakeBrevoClient(_ok_result("msg-abc"))

    rows = _process(reminder_row(), cfg=cfg, brevo=brevo)

    assert len(rows) == 2
    assert rows[0].status == "PENDING"
    assert rows[1].status == "SENT"
    assert rows[1].brevo_message_id == "msg-abc"
    # Both rows share the same send_key.
    assert rows[0].send_key == rows[1].send_key
    # The actual recipient on the row is the TEST_RECIPIENT, not the real one.
    assert rows[0].recipient_email == "dev@statfinity.local"


def test_process_row_sends_to_test_recipient_not_real():
    cfg = _cfg(TEST_RECIPIENT="dev@statfinity.local", DRY_RUN="false")
    brevo = FakeBrevoClient(_ok_result())

    _process(reminder_row(recipient_email="customer@real.com"),
             cfg=cfg, brevo=brevo)

    assert brevo.calls[0]["to_email"] == "dev@statfinity.local"


def test_process_row_failure_logs_pending_then_failed():
    cfg = _cfg(TEST_RECIPIENT="dev@statfinity.local", DRY_RUN="false")
    brevo = FakeBrevoClient(_fail_result())

    rows = _process(reminder_row(), cfg=cfg, brevo=brevo)

    assert len(rows) == 2
    assert rows[0].status == "PENDING"
    assert rows[1].status == "FAILED"
    assert "HTTP 500" in (rows[1].skip_reason or "")


def test_process_row_at_max_retries_is_skipped():
    cfg = _cfg(TEST_RECIPIENT="dev@statfinity.local", DRY_RUN="false",
               MAX_RETRIES="3")
    brevo = FakeBrevoClient(_ok_result())

    rows = process_row(
        reminder_row(), config=cfg, brevo_client=brevo,
        run_id=RUN_ID, sandbox=False, now=FIXED_NOW,
        prior_failed_attempts=3,   # already hit the limit
    )
    assert len(rows) == 1
    assert rows[0].status == "SKIPPED"
    assert rows[0].skip_reason == "max_retries_exceeded"
    assert brevo.calls == []


def test_process_row_below_max_retries_still_sends():
    cfg = _cfg(TEST_RECIPIENT="dev@statfinity.local", DRY_RUN="false",
               MAX_RETRIES="3")
    brevo = FakeBrevoClient(_ok_result())

    rows = process_row(
        reminder_row(), config=cfg, brevo_client=brevo,
        run_id=RUN_ID, sandbox=False, now=FIXED_NOW,
        prior_failed_attempts=2,   # 1 try left
    )
    assert any(r.status == "SENT" for r in rows)


def test_process_row_quote_uses_rep_display_name_and_reply_to():
    cfg = _cfg(FLOW="quotes", TEST_RECIPIENT="dev@statfinity.local", DRY_RUN="false")
    brevo = FakeBrevoClient(_ok_result())

    _process(quote_row(sales_rep_name="Katie"), cfg=cfg, brevo=brevo)

    call = brevo.calls[0]
    assert call["sender_email"] == "info@dannythomaspartyrentals.com"
    assert call["sender_name"]  == "Katie – Danny Thomas Party Rentals"
    assert call["reply_to_email"] == "katie@dannythomaspartyrentals.com"


def test_process_row_passes_idempotency_key_derived_from_send_key():
    cfg = _cfg(TEST_RECIPIENT="dev@statfinity.local", DRY_RUN="false")
    brevo = FakeBrevoClient(_ok_result())

    _process(reminder_row(), cfg=cfg, brevo=brevo)

    # Deterministic: UUID5(URL, send_key) always produces the same value.
    import uuid
    expected = str(uuid.uuid5(uuid.NAMESPACE_URL,
                              "REMINDER|R-001|2026-11-25|DELIVERY"))
    assert brevo.calls[0]["idempotency_key"] == expected


# -- run() end-to-end -------------------------------------------------------

def test_run_processes_all_candidates_and_returns_summary():
    cfg = _cfg(TEST_RECIPIENT="dev@statfinity.local", DRY_RUN="false",
               USE_TEST_VIEWS="true")
    rows_df = pl.DataFrame([
        reminder_row(),
        reminder_row(send_key="REMINDER|R-002|2026-11-25|PICKUP",
                     contract_no="R-002", step="PICKUP"),
        reminder_row(send_key="REMINDER|R-003|2026-11-25|DELIVERY",
                     contract_no="R-003", recipient_email=""),  # will skip
    ])
    bq = FakeBQClient(rows_df)
    brevo = FakeBrevoClient(_ok_result())
    writer = FakeWriter()

    summary = run(cfg, brevo_client=brevo, bq_client=bq,
                  log_writer=writer, now=FIXED_NOW)

    assert summary.total == 3
    assert summary.sent == 2
    assert summary.failed == 0
    assert summary.skipped == {"no_email": 1}
    assert summary.dry_run is False
    # 2 successful sends = 4 log rows (PENDING + SENT each), plus 1 SKIPPED
    assert len(writer.rows) == 5


def test_run_dry_run_writes_only_skipped_rows():
    cfg = _cfg(TEST_RECIPIENT="dev@statfinity.local", DRY_RUN="true")
    rows_df = pl.DataFrame([reminder_row(), reminder_row(
        send_key="REMINDER|R-002|2026-11-25|PICKUP",
        contract_no="R-002", step="PICKUP",
    )])
    bq = FakeBQClient(rows_df)
    brevo = FakeBrevoClient(_ok_result())
    writer = FakeWriter()

    summary = run(cfg, brevo_client=brevo, bq_client=bq,
                  log_writer=writer, now=FIXED_NOW)

    assert summary.total == 2
    assert summary.sent == 0
    assert summary.failed == 0
    assert summary.skipped == {"dry_run": 2}
    assert brevo.calls == []   # no calls were made


# -- handle_request (HTTP entry point for Cloud Functions) ------------------

class FakeRequest:
    """Minimal stand-in for Flask's request object — we only use `.args.get`."""
    def __init__(self, args: dict | None = None):
        self.args = args or {}


def _ok_summary(**overrides) -> RunSummary:
    base = dict(flow="reminders", run_id=RUN_ID, total=3, sent=3,
                failed=0, skipped={}, dry_run=False)
    base.update(overrides)
    return RunSummary(**base)


def test_handle_request_missing_flow_returns_400():
    body, status = handle_request(FakeRequest())
    assert status == 400
    assert "flow" in body["error"].lower()


def test_handle_request_invalid_flow_returns_400():
    body, status = handle_request(FakeRequest({"flow": "garbage"}))
    assert status == 400


def test_handle_request_valid_flow_returns_200_and_summary():
    req = FakeRequest({"flow": "reminders", "dry_run": "true"})
    with patch("brevo_sender.main.load_config") as mock_load, \
         patch("brevo_sender.main.BrevoClient") as mock_brevo_cls, \
         patch("brevo_sender.main.run") as mock_run:
        mock_load.return_value = SimpleNamespace(brevo_api_key="xkeysib-test")
        mock_run.return_value = _ok_summary(sent=5, total=5)

        body, status = handle_request(req)

    assert status == 200
    assert body["flow"] == "reminders"
    assert body["sent"] == 5
    assert body["failed"] == 0
    # Overrides from query params propagated
    assert mock_load.call_args.kwargs["overrides"] == {"DRY_RUN": "true"}
    assert mock_load.call_args.kwargs["flow"] == "reminders"


def test_handle_request_failure_returns_500():
    req = FakeRequest({"flow": "quotes"})
    with patch("brevo_sender.main.load_config") as mock_load, \
         patch("brevo_sender.main.BrevoClient"), \
         patch("brevo_sender.main.run") as mock_run:
        mock_load.return_value = SimpleNamespace(brevo_api_key="xkeysib-test")
        mock_run.return_value = _ok_summary(flow="quotes", sent=2, failed=1, total=3)

        body, status = handle_request(req)

    assert status == 500
    assert body["failed"] == 1


def test_handle_request_sandbox_flag_parsed_and_passed():
    req = FakeRequest({"flow": "reminders", "sandbox": "true"})
    with patch("brevo_sender.main.load_config") as mock_load, \
         patch("brevo_sender.main.BrevoClient"), \
         patch("brevo_sender.main.run") as mock_run:
        mock_load.return_value = SimpleNamespace(brevo_api_key="xkeysib-test")
        mock_run.return_value = _ok_summary()

        handle_request(req)

    assert mock_run.call_args.kwargs["sandbox"] is True


def test_handle_retry_request_delegates_to_handle_request():
    # Retry CF is the same logic; just verify the entry point works and
    # returns the same shape.
    req = FakeRequest({"flow": "reminders"})
    with patch("brevo_sender.main.load_config") as mock_load, \
         patch("brevo_sender.main.BrevoClient"), \
         patch("brevo_sender.main.run") as mock_run:
        mock_load.return_value = SimpleNamespace(brevo_api_key="xkeysib-test")
        mock_run.return_value = _ok_summary()

        body, status = handle_retry_request(req)

    assert status == 200
    assert body["flow"] == "reminders"


def test_handle_request_config_error_returns_500():
    req = FakeRequest({"flow": "reminders"})
    from brevo_sender.config import ConfigError
    with patch("brevo_sender.main.load_config", side_effect=ConfigError("BREVO_API_KEY not set")):
        body, status = handle_request(req)
    assert status == 500
    assert "BREVO_API_KEY" in body["error"]


def test_run_empty_dataframe():
    cfg = _cfg(TEST_RECIPIENT="dev@statfinity.local", DRY_RUN="false")
    empty = pl.DataFrame(schema={
        "send_key": pl.String, "contract_no": pl.String, "step": pl.String,
        "send_date": pl.Date, "window_code": pl.String, "eta_raw": pl.String,
        "recipient_email": pl.String, "customer_name": pl.String,
    })
    bq = FakeBQClient(empty)
    brevo = FakeBrevoClient(_ok_result())
    writer = FakeWriter()

    summary = run(cfg, brevo_client=brevo, bq_client=bq,
                  log_writer=writer, now=FIXED_NOW)

    assert summary.total == 0
    assert summary.sent == 0
    assert writer.rows == []
    assert brevo.calls == []
