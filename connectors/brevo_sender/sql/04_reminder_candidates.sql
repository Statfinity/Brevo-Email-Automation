-- reminder_candidates: tomorrow's deliveries and pickups, joined to POR for
-- the customer's email, excluding sub-rentals and anything already sent or
-- awaiting human review.
--
-- One row per contract + reminder_type (DELIVERY / PICKUP). Delivery and
-- pickup on the same day are separate grid rows and so are separate here.
--
-- Client decision (24 Nov 2026): the sender runs 7 days a week at 16:00 PT
-- and always reads "tomorrow's" rows. No special Friday-covers-weekend
-- or holiday-eve logic.

CREATE OR REPLACE VIEW `danny-thomas-party-rentals-db.nima_email.reminder_candidates` AS
SELECT
  CONCAT('REMINDER|', d.contract_no, '|',
         FORMAT_DATE('%Y-%m-%d', d.delivery_date), '|',
         d.reminder_type)                         AS send_key,
  'reminders'                                     AS flow,
  d.contract_no,
  d.reminder_type                                 AS step,       -- DELIVERY / PICKUP / UNKNOWN
  d.delivery_date                                 AS send_date,
  d.customer_name,
  d.window_code,
  d.eta_raw,
  d.file_modified_at,
  c.Email                                         AS recipient_email,
  c.CNUM                                          AS customer_no,
  t.OrderedBy,
  t.Contact
FROM `danny-thomas-party-rentals-db.nima_dispatch_dev.dispatch_log_current` AS d
LEFT JOIN `danny-thomas-party-rentals-db.POR.BI_CVW_Transactions` AS t
  ON t.`Contract No` = d.contract_no
LEFT JOIN `danny-thomas-party-rentals-db.POR.BI_CVW_Customers` AS c
  ON c.CNUM = t.`Customer No`
LEFT JOIN `danny-thomas-party-rentals-db.nima_email.send_log_latest` AS s
  ON s.send_key = CONCAT('REMINDER|', d.contract_no, '|',
                         FORMAT_DATE('%Y-%m-%d', d.delivery_date), '|',
                         d.reminder_type)
WHERE
  d.delivery_date   = DATE_ADD(CURRENT_DATE('America/Los_Angeles'), INTERVAL 1 DAY)
  -- is_subrental can be NULL in the grid; include both NULL and FALSE,
  -- drop only explicit TRUE.
  AND d.is_subrental IS NOT TRUE
  AND (s.status IS NULL OR s.status NOT IN ('SENT', 'PENDING'));
