-- send_log: append-only log of every email the brevo-sender tries to send.
--
-- Columns match the handoff spec (Build plan > BigQuery table).
-- Writes go via BigQuery LOAD jobs only (not streaming INSERTs or UPDATEs),
-- so rows can be read immediately after append and the table can be safely
-- re-run on failure.
--
-- Partitioning by DATE(logged_at) keeps per-day queries cheap.
-- Clustering by send_key + status speeds up the send_log_latest view.

CREATE TABLE IF NOT EXISTS `danny-thomas-party-rentals-db.nima_email.send_log` (
  send_key         STRING    NOT NULL,   -- e.g. REMINDER|42512|2026-11-21|DELIVERY
  flow             STRING    NOT NULL,   -- 'reminders' or 'quotes'
  contract_no      STRING,
  step             STRING,               -- DELIVERY, PICKUP, D3, D7, D14, D30
  template_id      INT64,
  recipient_email  STRING,
  status           STRING    NOT NULL,   -- PENDING, SENT, FAILED, SKIPPED
  skip_reason      STRING,               -- no_email, blocked, no_template, invalid_email, ...
  brevo_message_id STRING,
  run_id           STRING    NOT NULL,
  logged_at        TIMESTAMP NOT NULL
)
PARTITION BY DATE(logged_at)
CLUSTER BY send_key, status
OPTIONS (
  description = "Append-only log of every email the brevo-sender tries to send. Writes via LOAD jobs; no UPDATE."
);
