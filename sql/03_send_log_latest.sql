-- send_log_latest: one row per send_key, carrying its most recent log entry.
--
-- Used by the candidate views to drop any send_key that already has a
-- SENT or PENDING status, so the sender never re-sends or picks up a
-- send that previously crashed mid-flight (that requires a human check,
-- per handoff step 6).

CREATE OR REPLACE VIEW `danny-thomas-party-rentals-db.nima_email.send_log_latest` AS
SELECT *
FROM `danny-thomas-party-rentals-db.nima_email.send_log`
QUALIFY ROW_NUMBER() OVER (PARTITION BY send_key ORDER BY logged_at DESC) = 1;
