"""Orchestration: config -> candidates -> format -> Brevo -> send_log.

Run from the project root:

    uv run python -m brevo_sender.main --flow reminders --use-test-views

See README.md for the full argument list and safety switches.
"""

from __future__ import annotations

import argparse
import sys
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

import polars as pl

from brevo_sender.brevo_client import BrevoClient
from brevo_sender.candidates import read_quote_candidates, read_reminder_candidates
from brevo_sender.config import Config, ConfigError, load_config
from brevo_sender.exceptions_report import send_exception_report
from brevo_sender.formatters import (
    UnreadableEtaError,
    first_name_or_there,
    format_date_long,
    format_eta,
    is_valid_email,
    resolve_rep,
)
from brevo_sender.send_log import (
    LogRow,
    SendLogWriter,
    fetch_failed_attempts,
    make_failed,
    make_pending,
    make_run_id,
    make_sent,
    make_skipped,
)


@dataclass(frozen=True)
class RunSummary:
    flow: str
    run_id: str
    total: int
    sent: int
    failed: int
    skipped: dict[str, int]
    dry_run: bool


# -- Pure helpers (easy to test) --------------------------------------------

def pick_template_id(flow: str, step: str | None, template_map: dict[str, int]) -> int | None:
    """Look up template id from the step. Returns None if the step is unknown."""
    if not step:
        return None
    key = step if flow == "reminders" else f"QUOTE:{step}"
    return template_map.get(key)


def build_reminder_params(row: dict) -> dict:
    """Build the params dict for templates 1 (delivery) and 2 (pickup)."""
    eta = format_eta(row.get("eta_raw"), row.get("window_code"))
    send_date = row["send_date"]
    date_str = format_date_long(send_date)
    date_key = "Delivery_Date" if row["step"] == "DELIVERY" else "Pickup_Date"
    return {
        "Contract_Number": row["contract_no"],
        date_key: date_str,
        "ETA": eta.eta,
        "IsExact": eta.is_exact,
    }


def build_quote_params(row: dict) -> tuple[dict, "ResolvedRep"]:
    """Build params + resolved rep for quote templates 3-6."""
    rep = resolve_rep(row.get("sales_rep_name"))
    params = {
        "FirstName": first_name_or_there(row.get("OrderedBy"), row.get("Contact")),
        "QuoteNumber": row["contract_no"],
        "EventDate": format_date_long(row["event_date"]),
        "SalespersonName": rep.salesperson_name,
        "SalespersonEmail": rep.salesperson_email,
    }
    return params, rep


# Alias so the type checker is happy without importing from formatters here.
from brevo_sender.formatters import RepInfo as ResolvedRep  # noqa: E402


def pick_actual_recipient(config: Config, real_recipient: str | None) -> str | None:
    """Return the address Brevo actually receives.

    While TEST_RECIPIENT is set (every stage before pilot), the real address
    is swapped for the first test inbox. Only in production — when
    config.test_recipients is empty — does the real customer address flow through.
    """
    if config.test_recipients:
        return config.test_recipients[0]
    return real_recipient


def sender_block(flow: str, rep: ResolvedRep | None, config: Config) -> tuple[str, str, str | None]:
    """Return (sender_email, sender_name, reply_to_email) for this flow+row.

    Reminders use the static config values. Quotes use the rep's display name
    and reply-to when available; otherwise the info@ fallback.
    """
    if flow == "reminders":
        return (config.reminder_sender_email, config.reminder_sender_name, config.reminder_reply_to)
    # quotes
    assert rep is not None
    return (config.quote_sender_email, rep.display_name, rep.reply_to)


# -- Per-row processing -----------------------------------------------------

def process_row(
    row: dict,
    *,
    config: Config,
    brevo_client: BrevoClient,
    run_id: str,
    sandbox: bool,
    now: datetime,
    prior_failed_attempts: int = 0,
) -> list[LogRow]:
    """Decide what happens for one candidate and return the resulting send_log rows.

    Always returns at least one row. For a successful send this is PENDING + SENT (two
    rows). For any skip or failure it is one row with the reason.

    `prior_failed_attempts` is the number of previous FAILED rows for this send_key;
    when it reaches `config.max_retries`, the row is skipped with `max_retries_exceeded`
    without re-attempting.
    """
    flow = config.flow
    step = row.get("step")
    send_key = row["send_key"]
    contract_no = row.get("contract_no")
    recipient = row.get("recipient_email")

    # 0. Max retries guard: if we've already tried this send_key to the limit,
    #    don't attempt again. The row will show up in the exception report.
    if prior_failed_attempts >= config.max_retries:
        return [_skipped(flow, send_key, contract_no, step, None, recipient,
                         "max_retries_exceeded", run_id, now)]

    # 1. Template lookup.
    template_id = pick_template_id(flow, step, config.template_map)
    if template_id is None:
        return [_skipped(flow, send_key, contract_no, step, None, recipient,
                         "no_template", run_id, now)]

    # 2. Email checks: no email, bad format.
    if not recipient or not recipient.strip():
        return [_skipped(flow, send_key, contract_no, step, template_id, None,
                         "no_email", run_id, now)]
    if not is_valid_email(recipient):
        return [_skipped(flow, send_key, contract_no, step, template_id, recipient,
                         "invalid_email", run_id, now)]

    # 3. Build template params.
    rep: ResolvedRep | None = None
    try:
        if flow == "reminders":
            params = build_reminder_params(row)
        else:
            params, rep = build_quote_params(row)
    except UnreadableEtaError as e:
        return [_skipped(flow, send_key, contract_no, step, template_id, recipient,
                         f"unreadable_eta: {e}", run_id, now)]

    sender_email, sender_name, reply_to = sender_block(flow, rep, config)
    actual_recipient = pick_actual_recipient(config, recipient)

    # 4. Dry run: log and stop before the Brevo call.
    if config.dry_run:
        return [_skipped(flow, send_key, contract_no, step, template_id, recipient,
                         "dry_run", run_id, now)]

    # Belt and braces: pick_actual_recipient should never return empty when we
    # get here, but guard anyway.
    if not actual_recipient:
        return [_skipped(flow, send_key, contract_no, step, template_id, recipient,
                         "no_recipient_resolved", run_id, now)]

    # 5. Log PENDING, send, log SENT or FAILED.
    pending = make_pending(
        send_key=send_key, flow=flow, contract_no=contract_no, step=step,
        template_id=template_id, recipient_email=actual_recipient,
        run_id=run_id, now=now,
    )

    idem = str(uuid.uuid5(uuid.NAMESPACE_URL, send_key))
    tags = ["nima", flow] + ([step] if step else [])

    result = brevo_client.send(
        template_id=template_id,
        to_email=actual_recipient,
        params=params,
        tags=tags,
        idempotency_key=idem,
        sender_email=sender_email,
        sender_name=sender_name,
        reply_to_email=reply_to,
        sandbox=sandbox,
    )

    finished_at = datetime.now(timezone.utc)
    if result.status and 200 <= result.status < 300 and result.message_id:
        outcome = make_sent(pending, brevo_message_id=result.message_id, now=finished_at)
    else:
        outcome = make_failed(
            pending, reason=result.error or f"HTTP {result.status}", now=finished_at,
        )
    return [pending, outcome]


def _skipped(
    flow: str, send_key: str, contract_no: str | None, step: str | None,
    template_id: int | None, recipient_email: str | None,
    reason: str, run_id: str, now: datetime,
) -> LogRow:
    return make_skipped(
        send_key=send_key, flow=flow, contract_no=contract_no, step=step,
        template_id=template_id, recipient_email=recipient_email,
        skip_reason=reason, run_id=run_id, now=now,
    )


# -- Orchestration ----------------------------------------------------------

def run(
    config: Config,
    *,
    brevo_client: BrevoClient,
    bq_client=None,
    log_writer: SendLogWriter | None = None,
    sandbox: bool = False,
    now: datetime | None = None,
) -> RunSummary:
    now = now or datetime.now(timezone.utc)
    run_id = make_run_id(now)

    df: pl.DataFrame = (
        read_reminder_candidates(config, client=bq_client)
        if config.flow == "reminders"
        else read_quote_candidates(config, client=bq_client)
    )

    # Count of prior FAILED rows per send_key — drives the max-retries guard.
    # Safe no-op on an empty log (returns {}).
    try:
        prior_failures = fetch_failed_attempts(config, client=bq_client)
    except Exception:
        # If this lookup fails (e.g. table not yet created in a fresh env),
        # fall back to no-retry-history and continue.
        prior_failures = {}

    log_rows: list[LogRow] = []
    for row in df.iter_rows(named=True):
        send_key = row["send_key"]
        log_rows.extend(process_row(
            row, config=config, brevo_client=brevo_client,
            run_id=run_id, sandbox=sandbox, now=now,
            prior_failed_attempts=prior_failures.get(send_key, 0),
        ))

    writer = log_writer if log_writer is not None else SendLogWriter(config)
    writer.append(log_rows)

    # Fire-and-log the exception report. Any error sending it should not fail
    # the whole run, since the send_log already captured the real work.
    try:
        send_exception_report(
            config=config, brevo_client=brevo_client,
            log_rows=log_rows, run_id=run_id, flow=config.flow,
            sandbox=sandbox,
        )
    except Exception:
        # Deliberately silent: the real work is already logged in send_log.
        pass

    return RunSummary(
        flow=config.flow,
        run_id=run_id,
        total=df.height,
        sent=sum(1 for r in log_rows if r.status == "SENT"),
        failed=sum(1 for r in log_rows if r.status == "FAILED"),
        skipped=_skip_breakdown(log_rows),
        dry_run=config.dry_run,
    )


def _skip_breakdown(rows: list[LogRow]) -> dict[str, int]:
    out: dict[str, int] = {}
    for r in rows:
        if r.status == "SKIPPED" and r.skip_reason:
            # Group unreadable_eta variants together under the same bucket.
            key = r.skip_reason.split(":", 1)[0]
            out[key] = out.get(key, 0) + 1
    return out


# -- HTTP entry point (Cloud Functions) -------------------------------------

def handle_request(request):
    """HTTP entry point for Cloud Functions Gen2.

    Query parameters:
      flow            : required, 'reminders' or 'quotes'
      dry_run         : optional, 'true' or 'false' (default from env)
      use_test_views  : optional, 'true' (default from env)
      sandbox         : optional, 'true' (adds Brevo's X-Sib-Sandbox: drop)

    Secrets and defaults come from env vars set at deploy time:
      BREVO_API_KEY         (from Secret Manager; set via --set-secrets)
      DRY_RUN, TEST_RECIPIENT, USE_TEST_VIEWS, TEMPLATE_MAP,
      REMINDER_SENDER_EMAIL, REMINDER_SENDER_NAME, REMINDER_REPLY_TO,
      QUOTE_SENDER_EMAIL, BQ_PROJECT, BQ_DATASET  (from --set-env-vars)

    Returns (body, status_code): 200 on success, 400 on bad request,
    500 on config error or when any send failed.
    """
    flow = request.args.get("flow") if hasattr(request, "args") else None
    if flow not in ("reminders", "quotes"):
        return ({"error": "query param 'flow' must be 'reminders' or 'quotes'"}, 400)

    overrides: dict[str, str] = {}
    dry_run_arg = request.args.get("dry_run")
    if dry_run_arg is not None:
        overrides["DRY_RUN"] = dry_run_arg
    use_test_arg = request.args.get("use_test_views")
    if use_test_arg is not None:
        overrides["USE_TEST_VIEWS"] = use_test_arg

    sandbox = (request.args.get("sandbox", "") or "").lower() in ("true", "1", "yes", "y", "on")

    try:
        config = load_config(flow=flow, overrides=overrides or None)
    except ConfigError as e:
        return ({"error": f"config error: {e}"}, 500)

    brevo = BrevoClient(config.brevo_api_key)
    summary = run(config, brevo_client=brevo, sandbox=sandbox)

    body = {
        "flow": summary.flow,
        "run_id": summary.run_id,
        "total": summary.total,
        "sent": summary.sent,
        "failed": summary.failed,
        "skipped": summary.skipped,
        "dry_run": summary.dry_run,
    }
    status_code = 200 if summary.failed == 0 else 500
    return (body, status_code)


def handle_retry_request(request):
    """HTTP entry point for the retry CF.

    Same logic as `handle_request`: reads candidates, processes rows, logs.
    The difference is operational — this entry point is deployed as a
    separate Cloud Function on a shorter (hourly) schedule, so failures
    get re-attempted up to `MAX_RETRIES` before being parked in the
    exception report with `max_retries_exceeded`.

    Takes the same query params as `handle_request`.
    """
    return handle_request(request)


# -- CLI --------------------------------------------------------------------

def _print_summary(s: RunSummary) -> None:
    print(f"Flow:       {s.flow}")
    print(f"Run ID:     {s.run_id}")
    print(f"Candidates: {s.total}")
    if s.dry_run:
        print("DRY RUN: nothing sent via Brevo.")
    print(f"  SENT:    {s.sent}")
    print(f"  FAILED:  {s.failed}")
    for reason, count in sorted(s.skipped.items()):
        print(f"  SKIPPED ({reason}): {count}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Brevo email automation sender.")
    parser.add_argument("--flow", choices=["reminders", "quotes"], required=True)
    parser.add_argument("--dry-run", dest="dry_run", action="store_true", default=None,
                        help="Log only; do not call Brevo.")
    parser.add_argument("--no-dry-run", dest="dry_run", action="store_false",
                        help="Actually call Brevo. TEST_RECIPIENT still applies.")
    parser.add_argument("--sandbox", action="store_true",
                        help="Add Brevo's X-Sib-Sandbox: drop header; API returns 201 but no email arrives.")
    parser.add_argument("--use-test-views", action="store_true", default=None,
                        help="Read the *_test candidate views instead of production views.")
    parser.add_argument("--env-file", type=Path, default=Path(".env"),
                        help="Path to .env (default: .env in the current directory).")
    args = parser.parse_args(argv)

    overrides: dict[str, str] = {}
    if args.dry_run is not None:
        overrides["DRY_RUN"] = "true" if args.dry_run else "false"
    if args.use_test_views:
        overrides["USE_TEST_VIEWS"] = "true"

    config = load_config(
        env_file=args.env_file,
        flow=args.flow,
        overrides=overrides or None,
    )
    brevo = BrevoClient(config.brevo_api_key)

    summary = run(config, brevo_client=brevo, sandbox=args.sandbox)
    _print_summary(summary)
    return 0 if summary.failed == 0 else 1


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
