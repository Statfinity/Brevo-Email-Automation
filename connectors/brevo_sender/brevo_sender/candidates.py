"""Read candidate rows from BigQuery.

When `config.use_test_views` is True, this module reads from the inline-test
views (`*_test`) so local development has deterministic rows. When False,
it reads from the production views. The caller (main.py, tests) picks which.

Returns a Polars DataFrame. Row schema matches the SQL view's SELECT list.
"""

from __future__ import annotations

from typing import Protocol

import polars as pl

from brevo_sender.config import Config


class _BigQueryClient(Protocol):
    """The subset of google.cloud.bigquery.Client we actually use.

    Keeping this as a Protocol lets us inject a fake in tests without
    pulling in the real google-cloud-bigquery package there.
    """

    def query(self, sql: str) -> "_BigQueryJob": ...


class _BigQueryJob(Protocol):
    def to_arrow(self) -> object: ...   # pyarrow.Table; typed loosely to keep the stub light


def _view_name(flow: str, use_test_views: bool) -> str:
    if flow == "reminders":
        return "reminder_candidates_test" if use_test_views else "reminder_candidates"
    if flow == "quotes":
        return "quote_followup_candidates_test" if use_test_views else "quote_followup_candidates"
    raise ValueError(f"unknown flow: {flow!r}")


def _read(config: Config, flow: str, *, client: _BigQueryClient | None = None) -> pl.DataFrame:
    view = _view_name(flow, config.use_test_views)
    sql = f"SELECT * FROM `{config.bq_project}.{config.bq_dataset}.{view}`"
    bq = client or _default_client(config.bq_project)
    arrow_table = bq.query(sql).to_arrow()
    return pl.from_arrow(arrow_table)


def read_reminder_candidates(
    config: Config, *, client: _BigQueryClient | None = None
) -> pl.DataFrame:
    """Return tomorrow's reminder candidates (one row per contract + type)."""
    return _read(config, "reminders", client=client)


def read_quote_candidates(
    config: Config, *, client: _BigQueryClient | None = None
) -> pl.DataFrame:
    """Return today's quote follow-up candidates (one row per quote + step)."""
    return _read(config, "quotes", client=client)


def _default_client(project: str) -> _BigQueryClient:
    # Lazy import so tests and import-time users don't require google-cloud-bigquery
    # to be installed until they actually hit live BigQuery.
    from google.cloud import bigquery
    return bigquery.Client(project=project)
