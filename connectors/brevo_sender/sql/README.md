# BigQuery DDL for the Brevo email automation

Project: `danny-thomas-party-rentals-db`, location `US`.
Dataset: `nima_email`.

## Files (run in this order)

| # | File | What it does |
|---|---|---|
| 1 | `01_create_dataset.sql` | Creates the `nima_email` dataset in `US`. |
| 2 | `02_send_log.sql` | Creates the `send_log` table — append-only log of every email we try to send. |
| 3 | `03_send_log_latest.sql` | Creates the `send_log_latest` view — latest status per `send_key`. |
| 4 | `04_reminder_candidates.sql` | Creates the `reminder_candidates` view — tomorrow's deliveries and pickups, joined to POR for customer email. |
| 5 | `05_holidays.sql` | Creates the `holidays` table and loads closed dates for 2026 and 2027. |
| 6 | `06_quote_followup_candidates.sql` | Creates the `quote_followup_candidates` view — open quotes exactly 3, 7, 14 or 30 business days past `CreatedDate`. Depends on the `holidays` table. |
| 7 | `07_failed_events.sql` | Creates the `failed_events` view — just the rows from `send_log_latest` that are currently in a failure state (FAILED, or SKIPPED with a reason other than `dry_run`). Convenience view for the exception report and for eyeballing what needs attention. |

## Test views

`test/` holds versions of the candidate views that read from inline test data instead of POR / `nima_dispatch_dev`. Nothing in those source datasets is modified. See `test/README.md` for expected rows.

| File | Creates |
|---|---|
| `test/01_reminder_candidates_test.sql` | `nima_email.reminder_candidates_test` |
| `test/02_quote_followup_candidates_test.sql` | `nima_email.quote_followup_candidates_test` |

## Verifying the views

```sql
-- Production: returns rows only if there are deliveries scheduled for tomorrow (Pacific).
SELECT * FROM `danny-thomas-party-rentals-db.nima_email.reminder_candidates` LIMIT 20;

-- Production: returns rows only if any open quote hits day 3, 7, 14 or 30 business days today.
SELECT * FROM `danny-thomas-party-rentals-db.nima_email.quote_followup_candidates` LIMIT 20;

-- Everything currently in a failure state (SKIPPED non-dry_run + FAILED).
SELECT * FROM `danny-thomas-party-rentals-db.nima_email.failed_events`
ORDER BY logged_at DESC;

-- Test views: deterministic row counts, independent of live POR data.
SELECT * FROM `danny-thomas-party-rentals-db.nima_email.reminder_candidates_test` ORDER BY contract_no;
SELECT * FROM `danny-thomas-party-rentals-db.nima_email.quote_followup_candidates_test` ORDER BY contract_no;
```

The dev dataset `nima_dispatch_dev` currently holds historical grid rows (last `delivery_date` = 2026-11-08), so the production reminder view returns no rows until the ingest picks up fresh data.
