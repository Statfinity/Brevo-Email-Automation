"""Tests for the BigQuery candidate readers.

Uses a fake BigQuery client that returns a Polars-backed Arrow table.
No network, no google-cloud-bigquery needed for these tests.
"""

from __future__ import annotations

from dataclasses import replace

import polars as pl
import pytest

from brevo_sender.candidates import read_quote_candidates, read_reminder_candidates
from brevo_sender.config import load_config


# -- Fake BigQuery -----------------------------------------------------------

class _FakeJob:
    def __init__(self, df: pl.DataFrame):
        self._df = df

    def to_arrow(self):
        return self._df.to_arrow()


class FakeBQClient:
    """Records every SQL it is asked to run and returns the queued DataFrame."""

    def __init__(self, df: pl.DataFrame):
        self._df = df
        self.queries: list[str] = []

    def query(self, sql: str) -> _FakeJob:
        self.queries.append(sql)
        return _FakeJob(self._df)


def _cfg(**overrides):
    base = {
        "BREVO_API_KEY": "xkeysib-test",
        "FLOW": "reminders",
    }
    base.update(overrides)
    return load_config(overrides=base)


def _sample_reminder_df() -> pl.DataFrame:
    return pl.DataFrame({
        "send_key": ["REMINDER|R-001|2026-11-25|DELIVERY"],
        "flow": ["reminders"],
        "contract_no": ["R-001"],
        "step": ["DELIVERY"],
        "recipient_email": ["alice@test.local"],
    })


def _sample_quote_df() -> pl.DataFrame:
    return pl.DataFrame({
        "send_key": ["QUOTE|Q-001|D3"],
        "flow": ["quotes"],
        "contract_no": ["Q-001"],
        "step": ["D3"],
        "recipient_email": ["dan@test.local"],
    })


# -- read_reminder_candidates -----------------------------------------------

def test_reminder_reads_prod_view_by_default():
    cfg = _cfg()
    fake = FakeBQClient(_sample_reminder_df())

    df = read_reminder_candidates(cfg, client=fake)

    assert df.shape == (1, 5)
    assert df["contract_no"][0] == "R-001"
    assert len(fake.queries) == 1
    assert "nima_email.reminder_candidates`" in fake.queries[0]
    assert "reminder_candidates_test" not in fake.queries[0]


def test_reminder_reads_test_view_when_flag_set():
    cfg = _cfg(USE_TEST_VIEWS="true")
    fake = FakeBQClient(_sample_reminder_df())

    read_reminder_candidates(cfg, client=fake)

    assert "nima_email.reminder_candidates_test`" in fake.queries[0]


def test_reminder_uses_configured_project_and_dataset():
    cfg = replace(_cfg(), bq_project="my-project", bq_dataset="my_dataset")
    fake = FakeBQClient(_sample_reminder_df())

    read_reminder_candidates(cfg, client=fake)

    assert "`my-project.my_dataset.reminder_candidates`" in fake.queries[0]


# -- read_quote_candidates --------------------------------------------------

def test_quote_reads_prod_view_by_default():
    cfg = _cfg(FLOW="quotes")
    fake = FakeBQClient(_sample_quote_df())

    df = read_quote_candidates(cfg, client=fake)

    assert df["contract_no"][0] == "Q-001"
    assert "nima_email.quote_followup_candidates`" in fake.queries[0]
    assert "quote_followup_candidates_test" not in fake.queries[0]


def test_quote_reads_test_view_when_flag_set():
    cfg = _cfg(FLOW="quotes", USE_TEST_VIEWS="true")
    fake = FakeBQClient(_sample_quote_df())

    read_quote_candidates(cfg, client=fake)

    assert "nima_email.quote_followup_candidates_test`" in fake.queries[0]


def test_empty_result_returns_empty_dataframe():
    cfg = _cfg()
    empty = pl.DataFrame(schema={"send_key": pl.String, "contract_no": pl.String})
    fake = FakeBQClient(empty)

    df = read_reminder_candidates(cfg, client=fake)

    assert df.shape == (0, 2)
