# BigQuery DDL for the Brevo email automation

Project: `danny-thomas-party-rentals-db`, location `US`.
New dataset: `nima_email`.

## Files (run in this order)

| # | File | What it does |
|---|---|---|
| 1 | `01_create_dataset.sql` | Creates the `nima_email` dataset in `US`. |
| 2 | `02_send_log.sql` | Creates the `send_log` table — append-only log of every email we try to send. |
| 3 | `03_send_log_latest.sql` | Creates the `send_log_latest` view — latest status per `send_key`. |
| 4 | `04_reminder_candidates.sql` | Creates the `reminder_candidates` view — tomorrow's deliveries and pickups, joined to POR for customer email. |

## Still to add (blocked on client answers)

- `05_quote_followup_candidates.sql` — blocked on calendar vs business days for quote age.

## Verifying the views

```sql
-- Quick smoke test. Returns rows only if there are deliveries scheduled for tomorrow (Pacific).
SELECT * FROM `danny-thomas-party-rentals-db.nima_email.reminder_candidates` LIMIT 20;

-- To eyeball the join against real data, substitute a past date that exists in the grid.
-- See brevo_handoff.md and PROJECT_CONTEXT.md for the data layout.
```

The dev dataset `nima_dispatch_dev` currently holds historical rows (last `delivery_date` = 2026-11-08), so the view will be empty until the ingest runs fresh data.
