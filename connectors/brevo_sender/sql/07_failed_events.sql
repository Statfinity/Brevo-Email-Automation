-- failed_events: a view over send_log_latest showing only the rows that
-- currently need human attention — FAILED sends and non-dry_run SKIPPED rows.
--
-- Because this is a view over send_log_latest (not send_log), a send_key
-- that was FAILED earlier but later successfully retried shows as SENT and
-- drops out of this view. "Failed" here means "latest status is a failure
-- state right now", not "ever failed".
--
-- Zero maintenance: every append to send_log updates this view
-- automatically through send_log_latest.

CREATE OR REPLACE VIEW `danny-thomas-party-rentals-db.nima_email.failed_events` AS
SELECT
  send_key,
  flow,
  contract_no,
  step,
  template_id,
  recipient_email,
  status,                 -- FAILED or SKIPPED
  skip_reason,            -- no_email, invalid_email, no_template, unreadable_eta, max_retries_exceeded, HTTP ...
  brevo_message_id,
  run_id,
  logged_at
FROM `danny-thomas-party-rentals-db.nima_email.send_log_latest`
WHERE status = 'FAILED'
   OR (status = 'SKIPPED' AND IFNULL(skip_reason, '') != 'dry_run');
