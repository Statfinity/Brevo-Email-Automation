"""Tests for the send_log writer and factories.

No network, no google-cloud-bigquery needed. A fake client records every
load_table_from_json call so we can assert on the payload.
"""

from __future__ import annotations

from datetime import datetime, timezone

import pytest

from brevo_sender.config import load_config
from brevo_sender.send_log import (
    LogRow,
    SendLogWriter,
    make_failed,
    make_pending,
    make_run_id,
    make_sent,
    make_skipped,
    row_to_dict,
)


# -- Fake BigQuery -----------------------------------------------------------

class _FakeJob:
    def __init__(self) -> None:
        self.result_called = False

    def result(self):
        self.result_called = True
        return None


class FakeBQClient:
    def __init__(self) -> None:
        self.calls: list[tuple[list[dict], str]] = []
        self.last_job: _FakeJob | None = None

    def load_table_from_json(self, json_rows: list[dict], destination: str) -> _FakeJob:
        # Store a shallow copy so later mutations don't change what we recorded.
        self.calls.append((list(json_rows), destination))
        self.last_job = _FakeJob()
        return self.last_job


# -- Fixtures ----------------------------------------------------------------

FIXED_NOW = datetime(2026, 11, 24, 14, 30, 22, tzinfo=timezone.utc)
RUN_ID = "20261124T143022Z"


def _cfg(**overrides):
    base = {
        "BREVO_API_KEY": "xkeysib-test",
        "FLOW": "reminders",
    }
    base.update(overrides)
    return load_config(overrides=base)


def _sample_pending(run_id: str = RUN_ID) -> LogRow:
    return make_pending(
        send_key="REMINDER|R-001|2026-11-25|DELIVERY",
        flow="reminders",
        contract_no="R-001",
        step="DELIVERY",
        template_id=1,
        recipient_email="alice@test.local",
        run_id=run_id,
        now=FIXED_NOW,
    )


# -- make_run_id -------------------------------------------------------------

def test_make_run_id_format():
    assert make_run_id(FIXED_NOW) == RUN_ID


def test_make_run_id_uses_utc_by_default():
    rid = make_run_id()
    assert rid.endswith("Z")
    assert len(rid) == 16  # YYYYMMDDTHHMMSSZ


# -- Factories ---------------------------------------------------------------

def test_make_pending_fields():
    row = _sample_pending()
    assert row.status == "PENDING"
    assert row.send_key == "REMINDER|R-001|2026-11-25|DELIVERY"
    assert row.flow == "reminders"
    assert row.contract_no == "R-001"
    assert row.step == "DELIVERY"
    assert row.template_id == 1
    assert row.recipient_email == "alice@test.local"
    assert row.skip_reason is None
    assert row.brevo_message_id is None
    assert row.run_id == RUN_ID
    assert row.logged_at == FIXED_NOW


def test_make_sent_preserves_pending_fields_and_adds_message_id():
    pending = _sample_pending()
    later = datetime(2026, 11, 24, 14, 30, 45, tzinfo=timezone.utc)
    sent = make_sent(pending, brevo_message_id="msg-xyz", now=later)
    assert sent.status == "SENT"
    assert sent.brevo_message_id == "msg-xyz"
    assert sent.send_key == pending.send_key
    assert sent.flow == pending.flow
    assert sent.run_id == pending.run_id
    assert sent.logged_at == later  # the SENT row gets its own timestamp


def test_make_failed_preserves_pending_fields_and_adds_reason():
    pending = _sample_pending()
    failed = make_failed(pending, reason="HTTP 500: upstream error")
    assert failed.status == "FAILED"
    assert failed.skip_reason == "HTTP 500: upstream error"
    assert failed.brevo_message_id is None
    assert failed.send_key == pending.send_key


def test_make_skipped_fields():
    row = make_skipped(
        send_key="REMINDER|R-006|2026-11-25|DELIVERY",
        flow="reminders",
        contract_no="R-006",
        step="DELIVERY",
        template_id=1,
        recipient_email=None,
        skip_reason="no_email",
        run_id=RUN_ID,
        now=FIXED_NOW,
    )
    assert row.status == "SKIPPED"
    assert row.skip_reason == "no_email"
    assert row.recipient_email is None


# -- Serialization -----------------------------------------------------------

def test_row_to_dict_shape_and_iso_timestamp():
    row = _sample_pending()
    d = row_to_dict(row)
    assert d == {
        "send_key": "REMINDER|R-001|2026-11-25|DELIVERY",
        "flow": "reminders",
        "contract_no": "R-001",
        "step": "DELIVERY",
        "template_id": 1,
        "recipient_email": "alice@test.local",
        "status": "PENDING",
        "skip_reason": None,
        "brevo_message_id": None,
        "run_id": RUN_ID,
        "logged_at": "2026-11-24T14:30:22+00:00",
    }


# -- SendLogWriter ----------------------------------------------------------

def test_append_empty_is_a_noop():
    cfg = _cfg()
    fake = FakeBQClient()
    writer = SendLogWriter(cfg, client=fake)

    writer.append([])

    assert fake.calls == []


def test_append_one_row():
    cfg = _cfg()
    fake = FakeBQClient()
    writer = SendLogWriter(cfg, client=fake)

    writer.append([_sample_pending()])

    assert len(fake.calls) == 1
    rows, destination = fake.calls[0]
    assert destination == "danny-thomas-party-rentals-db.nima_email.send_log"
    assert len(rows) == 1
    assert rows[0]["status"] == "PENDING"
    assert rows[0]["send_key"] == "REMINDER|R-001|2026-11-25|DELIVERY"
    assert fake.last_job is not None and fake.last_job.result_called


def test_append_multiple_rows_in_one_load_job():
    cfg = _cfg()
    fake = FakeBQClient()
    writer = SendLogWriter(cfg, client=fake)

    pending = _sample_pending()
    sent = make_sent(pending, brevo_message_id="msg-1")
    writer.append([pending, sent])

    assert len(fake.calls) == 1   # one load job, not two
    rows, _ = fake.calls[0]
    assert len(rows) == 2
    assert [r["status"] for r in rows] == ["PENDING", "SENT"]


def test_writer_table_id_uses_config():
    from dataclasses import replace as dc_replace
    cfg = dc_replace(_cfg(), bq_project="my-project", bq_dataset="my_ds")
    fake = FakeBQClient()
    writer = SendLogWriter(cfg, client=fake)

    assert writer.table_id == "my-project.my_ds.send_log"


# -- fetch_failed_attempts --------------------------------------------------

def test_fetch_failed_attempts_returns_counts():
    import polars as pl
    from brevo_sender.send_log import fetch_failed_attempts

    class _FakeJob:
        def __init__(self, df):
            self._df = df
        def to_arrow(self):
            return self._df.to_arrow()

    class _FakeClient:
        def __init__(self, df):
            self._df = df
            self.queries: list[str] = []
        def query(self, sql: str):
            self.queries.append(sql)
            return _FakeJob(self._df)

    df = pl.DataFrame({
        "send_key": ["REMINDER|R-1|2026-11-28|DELIVERY", "QUOTE|Q-1|D3"],
        "n": [2, 1],
    })
    client = _FakeClient(df)
    result = fetch_failed_attempts(_cfg(), client=client)
    assert result == {
        "REMINDER|R-1|2026-11-28|DELIVERY": 2,
        "QUOTE|Q-1|D3": 1,
    }
    assert len(client.queries) == 1
    assert "status = 'FAILED'" in client.queries[0]


def test_fetch_failed_attempts_empty_result():
    import polars as pl
    from brevo_sender.send_log import fetch_failed_attempts

    class _FakeJob:
        def to_arrow(self):
            return pl.DataFrame(schema={"send_key": pl.String, "n": pl.Int64}).to_arrow()

    class _FakeClient:
        def query(self, sql: str):
            return _FakeJob()

    assert fetch_failed_attempts(_cfg(), client=_FakeClient()) == {}


def test_append_propagates_load_job_exceptions():
    class _BoomJob:
        def result(self):
            raise RuntimeError("bq blew up")

    class _BoomClient:
        def load_table_from_json(self, json_rows, destination):
            return _BoomJob()

    writer = SendLogWriter(_cfg(), client=_BoomClient())
    with pytest.raises(RuntimeError, match="bq blew up"):
        writer.append([_sample_pending()])
