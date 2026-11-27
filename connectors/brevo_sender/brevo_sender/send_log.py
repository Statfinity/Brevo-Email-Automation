"""Append-only writer for the nima_email.send_log table.

Writes go via BigQuery LOAD jobs (not streaming INSERTs or UPDATEs), as the
handoff requires. Streaming-buffer rows can't be UPDATE'd, and load jobs
let us treat the table as an immutable audit trail.

Usage (in main.py):

    run_id = make_run_id()
    pendings = [make_pending(send_key=..., flow=..., ..., run_id=run_id) for ...]
    writer = SendLogWriter(config)
    writer.append(pendings)                       # mark as attempted
    ... call Brevo, build results ...
    writer.append(results)                        # mark SENT / FAILED / SKIPPED
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import datetime, timezone
from typing import Literal, Protocol

from brevo_sender.config import Config


Status = Literal["PENDING", "SENT", "FAILED", "SKIPPED"]


@dataclass(frozen=True)
class LogRow:
    send_key: str
    flow: str                          # 'reminders' or 'quotes'
    contract_no: str | None
    step: str | None                   # DELIVERY / PICKUP / D3 / D7 / D14 / D30
    template_id: int | None
    recipient_email: str | None
    status: Status
    skip_reason: str | None
    brevo_message_id: str | None
    run_id: str
    logged_at: datetime


# -- Factories ---------------------------------------------------------------

def make_run_id(now: datetime | None = None) -> str:
    """UTC-timestamp run id, e.g. 20261124T143022Z."""
    now = now or datetime.now(timezone.utc)
    return now.strftime("%Y%m%dT%H%M%SZ")


def make_pending(
    *,
    send_key: str,
    flow: str,
    contract_no: str | None,
    step: str | None,
    template_id: int | None,
    recipient_email: str | None,
    run_id: str,
    now: datetime | None = None,
) -> LogRow:
    return LogRow(
        send_key=send_key,
        flow=flow,
        contract_no=contract_no,
        step=step,
        template_id=template_id,
        recipient_email=recipient_email,
        status="PENDING",
        skip_reason=None,
        brevo_message_id=None,
        run_id=run_id,
        logged_at=now or datetime.now(timezone.utc),
    )


def make_sent(pending: LogRow, *, brevo_message_id: str, now: datetime | None = None) -> LogRow:
    return replace(
        pending,
        status="SENT",
        brevo_message_id=brevo_message_id,
        logged_at=now or datetime.now(timezone.utc),
    )


def make_failed(pending: LogRow, *, reason: str, now: datetime | None = None) -> LogRow:
    return replace(
        pending,
        status="FAILED",
        skip_reason=reason,
        logged_at=now or datetime.now(timezone.utc),
    )


def make_skipped(
    *,
    send_key: str,
    flow: str,
    contract_no: str | None,
    step: str | None,
    template_id: int | None,
    recipient_email: str | None,
    skip_reason: str,
    run_id: str,
    now: datetime | None = None,
) -> LogRow:
    return LogRow(
        send_key=send_key,
        flow=flow,
        contract_no=contract_no,
        step=step,
        template_id=template_id,
        recipient_email=recipient_email,
        status="SKIPPED",
        skip_reason=skip_reason,
        brevo_message_id=None,
        run_id=run_id,
        logged_at=now or datetime.now(timezone.utc),
    )


# -- Serialization -----------------------------------------------------------

def row_to_dict(row: LogRow) -> dict:
    """Turn a LogRow into the JSON shape BigQuery's load_table_from_json expects."""
    return {
        "send_key": row.send_key,
        "flow": row.flow,
        "contract_no": row.contract_no,
        "step": row.step,
        "template_id": row.template_id,
        "recipient_email": row.recipient_email,
        "status": row.status,
        "skip_reason": row.skip_reason,
        "brevo_message_id": row.brevo_message_id,
        "run_id": row.run_id,
        # BigQuery accepts ISO-8601 with timezone for TIMESTAMP columns.
        "logged_at": row.logged_at.isoformat(),
    }


# -- Writer ------------------------------------------------------------------

class _BigQueryLoadClient(Protocol):
    def load_table_from_json(self, json_rows: list[dict], destination: str) -> "_LoadJob": ...


class _LoadJob(Protocol):
    def result(self) -> object: ...


class SendLogWriter:
    def __init__(self, config: Config, *, client: _BigQueryLoadClient | None = None) -> None:
        self._config = config
        self._client = client or _default_client(config.bq_project)
        self._table_id = f"{config.bq_project}.{config.bq_dataset}.send_log"

    @property
    def table_id(self) -> str:
        return self._table_id

    def append(self, rows: list[LogRow]) -> None:
        """Append one or more rows. No-op if rows is empty."""
        if not rows:
            return
        json_rows = [row_to_dict(r) for r in rows]
        job = self._client.load_table_from_json(json_rows, self._table_id)
        job.result()  # blocks until the load finishes; raises on failure


def _default_client(project: str) -> _BigQueryLoadClient:
    # Lazy import so unit tests don't require google-cloud-bigquery installed.
    from google.cloud import bigquery
    return bigquery.Client(project=project)


# -- Failed-attempts lookup --------------------------------------------------

class _BigQueryQueryClient(Protocol):
    def query(self, sql: str) -> "_QueryJob": ...


class _QueryJob(Protocol):
    def to_arrow(self) -> object: ...


def fetch_failed_attempts(
    config: Config,
    *,
    client: _BigQueryQueryClient | None = None,
    window_hours: int = 48,
) -> dict[str, int]:
    """Return {send_key: number of FAILED rows} within the last `window_hours`.

    The main.py orchestration uses this to enforce `MAX_RETRIES` per send_key:
    if a row's count is already at the limit, it is SKIPPED with reason
    `max_retries_exceeded` instead of being re-attempted.
    """
    sql = (
        f"SELECT send_key, COUNT(*) AS n "
        f"FROM `{config.bq_project}.{config.bq_dataset}.send_log` "
        f"WHERE status = 'FAILED' "
        f"AND logged_at > TIMESTAMP_SUB(CURRENT_TIMESTAMP(), INTERVAL {window_hours} HOUR) "
        f"GROUP BY send_key"
    )
    bq = client or _query_client(config.bq_project)
    import polars as pl
    arrow_table = bq.query(sql).to_arrow()
    df = pl.from_arrow(arrow_table)
    return {row["send_key"]: int(row["n"]) for row in df.iter_rows(named=True)}


def _query_client(project: str) -> _BigQueryQueryClient:
    from google.cloud import bigquery
    return bigquery.Client(project=project)
