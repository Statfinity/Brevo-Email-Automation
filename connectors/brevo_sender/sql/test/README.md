# Test views

Views that mirror the production candidate views but read from **inline test data**. Nothing in POR or `nima_dispatch_dev` is modified.

## Files

| File | Creates |
|---|---|
| `01_reminder_candidates_test.sql` | `nima_email.reminder_candidates_test` |
| `02_quote_followup_candidates_test.sql` | `nima_email.quote_followup_candidates_test` |

Prerequisite: the production dataset, `send_log_latest`, and `holidays` must exist (run the files in `../sql/` first).

## reminder_candidates_test

Test data lives inside the view DDL. "Tomorrow" is relative to `CURRENT_DATE('America/Los_Angeles')` at query time, so the view works any day.

### Expected rows (6)

| contract_no | step | window_code | reason |
|---|---|---|---|
| R-001 | DELIVERY | 8-12 | standard window |
| R-002 | PICKUP | 10-2 | standard window |
| R-003 | DELIVERY | EXACT | exact-time |
| R-004 | DELIVERY | OTHER | non-standard window |
| R-006 | DELIVERY | 8-12 | blank email — appears in view; Python will SKIP with reason `no_email` |
| R-007 | DELIVERY | 8-12 | `is_subrental` NULL — included after the IS NOT TRUE fix |

### Expected to be filtered out

| contract_no | why |
|---|---|
| S-005 | `is_subrental = TRUE` |
| R-008 | date is today, not tomorrow |

### Run

```sql
SELECT * FROM `danny-thomas-party-rentals-db.nima_email.reminder_candidates_test`
ORDER BY contract_no;
-- Expect 6 rows.
```

## quote_followup_candidates_test

Business-day math needs a stable "today", so `pretend_today` is hardcoded to **2026-11-24**. The holidays table is used for real (which is why the view depends on `holidays` being deployed).

### Expected rows (5)

| contract_no | step | stat | note |
|---|---|---|---|
| Q-001 | D3  | Q  | created 2026-11-19 |
| Q-002 | D7  | QJ | created 2026-11-13 |
| Q-003 | D14 | Q  | created 2026-11-04 |
| Q-004 | D30 | Q  | created 2026-10-13 |
| Q-008 | D3  | Q  | created 2026-11-19, no rep — Python applies fallback |

### Expected to be filtered out

| contract_no | why |
|---|---|
| Q-005 | day 5 (not in {3, 7, 14, 30}) |
| Q-006 | `Stat = QC` (closed) |
| Q-007 | event date in the past |

### Run

```sql
SELECT * FROM `danny-thomas-party-rentals-db.nima_email.quote_followup_candidates_test`
ORDER BY contract_no;
-- Expect 5 rows.
```

## Dropping the test views

```sql
DROP VIEW IF EXISTS `danny-thomas-party-rentals-db.nima_email.reminder_candidates_test`;
DROP VIEW IF EXISTS `danny-thomas-party-rentals-db.nima_email.quote_followup_candidates_test`;
```
