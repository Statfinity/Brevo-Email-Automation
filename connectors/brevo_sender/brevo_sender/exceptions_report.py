"""Exception report email.

Called at the end of a run. If there are FAILED or SKIPPED rows (except
dry_run), builds an HTML summary and sends it to `config.exception_recipient`
via the Brevo client.

Email body is plain inline HTML; no Brevo template. Sender matches the
reminder sender (marketing@) so the client sees the same sender identity.
"""

from __future__ import annotations

import html as _html
import uuid

from brevo_sender.brevo_client import BrevoClient, SendResult
from brevo_sender.config import Config
from brevo_sender.send_log import LogRow


def failures_to_report(rows: list[LogRow]) -> list[LogRow]:
    """Return log rows that belong in the exception report.

    Includes FAILED rows and SKIPPED rows for every reason except `dry_run`.
    """
    out: list[LogRow] = []
    for r in rows:
        if r.status == "FAILED":
            out.append(r)
        elif r.status == "SKIPPED" and (r.skip_reason or "") != "dry_run":
            out.append(r)
    return out


def build_html_report(rows: list[LogRow], *, run_id: str, flow: str) -> str:
    """Build the HTML body for the exception report email."""
    header = (
        '<html><body style="font-family: Arial, sans-serif; color:#222;">'
        '<h2 style="margin:0 0 8px 0;">brevo-sender exception report</h2>'
        f'<p style="margin:0 0 16px 0;">'
        f'Flow: <b>{_e(flow)}</b><br>'
        f'Run ID: <code>{_e(run_id)}</code><br>'
        f'Total failures: <b>{len(rows)}</b>'
        '</p>'
        '<table border="1" cellpadding="6" cellspacing="0" '
        'style="border-collapse: collapse; font-size: 14px;">'
        '<thead style="background:#f0f0f0;">'
        '<tr>'
        '<th align="left">Status</th>'
        '<th align="left">Reason</th>'
        '<th align="left">Flow</th>'
        '<th align="left">Step</th>'
        '<th align="left">Contract</th>'
        '<th align="left">Recipient</th>'
        '<th align="left">Logged At (UTC)</th>'
        '</tr></thead><tbody>'
    )
    body_cells = []
    for r in rows:
        body_cells.append(
            '<tr>'
            f'<td>{_e(r.status)}</td>'
            f'<td>{_e(r.skip_reason or "-")}</td>'
            f'<td>{_e(r.flow)}</td>'
            f'<td>{_e(r.step or "-")}</td>'
            f'<td>{_e(r.contract_no or "-")}</td>'
            f'<td>{_e(r.recipient_email or "-")}</td>'
            f'<td>{_e(r.logged_at.isoformat())}</td>'
            '</tr>'
        )
    footer = (
        '</tbody></table>'
        '<p style="margin-top:16px; font-size:12px; color:#666;">'
        'This is an automated system message from brevo-sender. '
        'See the <code>send_log</code> table in BigQuery for full history.'
        '</p>'
        '</body></html>'
    )
    return header + "\n".join(body_cells) + footer


def _e(s: str) -> str:
    """HTML-escape a string for safe inclusion in cells."""
    return _html.escape(s, quote=True)


def send_exception_report(
    *,
    config: Config,
    brevo_client: BrevoClient,
    log_rows: list[LogRow],
    run_id: str,
    flow: str,
    sandbox: bool = False,
) -> SendResult | None:
    """Email the exception report if there is anything to report.

    Returns None when there are no failures or no `EXCEPTION_RECIPIENT`
    configured. Returns the Brevo send result otherwise.
    """
    failures = failures_to_report(log_rows)
    if not failures:
        return None
    if not config.exception_recipient:
        return None

    html = build_html_report(failures, run_id=run_id, flow=flow)
    subject = f"[brevo-sender] {len(failures)} failure(s) in {flow} run {run_id}"
    # Deterministic key: one report per run_id+flow, so repeat calls are idempotent.
    idem = str(uuid.uuid5(uuid.NAMESPACE_URL, f"EXCEPTION|{run_id}|{flow}"))

    return brevo_client.send_html(
        subject=subject,
        html=html,
        to_email=config.exception_recipient,
        tags=["nima", "exception-report", flow],
        idempotency_key=idem,
        sender_email=config.reminder_sender_email,
        sender_name=config.reminder_sender_name,
        reply_to_email=config.reminder_reply_to,
        sandbox=sandbox,
    )
