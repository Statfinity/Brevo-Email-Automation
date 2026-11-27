-- reminder_candidates_test
--
-- Same shape and logic as reminder_candidates, but reads from inline test
-- data instead of the real dispatch and POR tables. Nothing in POR or
-- nima_dispatch_dev is touched.
--
-- Test data is calibrated so "tomorrow" is relative to the day the view
-- is queried.
--
-- Expected row counts after Python processing:
--   SENT     : 5  (R-001, R-002, R-003, R-004, R-007)
--   SKIPPED  : 3  (R-006 no_email, R-009 invalid_email, R-010 no_template)

CREATE OR REPLACE VIEW `danny-thomas-party-rentals-db.nima_email.reminder_candidates_test` AS
WITH
params AS (
  SELECT
    CURRENT_DATE('America/Los_Angeles')                           AS today,
    DATE_ADD(CURRENT_DATE('America/Los_Angeles'), INTERVAL 1 DAY) AS tomorrow
),

-- Fake dispatch grid rows (mirrors nima_dispatch_dev.dispatch_log_current)
test_dispatch AS (
  SELECT * FROM UNNEST([
    -- Expected to appear and send successfully:
    STRUCT('R-001'  AS contract_no, 'DELIVERY' AS reminder_type, (SELECT tomorrow FROM params) AS delivery_date,
           'ACME CORP'       AS customer_name, '8-12'  AS window_code, '8:00am-12:00pm' AS eta_raw, FALSE AS is_subrental),
    STRUCT('R-002',  'PICKUP',  (SELECT tomorrow FROM params), 'BETA LLC',       '10-2',  '10:00am-2:00pm', FALSE),
    STRUCT('R-003',  'DELIVERY',(SELECT tomorrow FROM params), 'GAMMA CO',       'EXACT', '@9:00AM',         FALSE),
    STRUCT('R-004',  'DELIVERY',(SELECT tomorrow FROM params), 'DELTA INC',      'OTHER', '8:00am-10:00am',  FALSE),
    -- is_subrental = NULL (should still appear after the IS NOT TRUE fix):
    STRUCT('R-007',  'DELIVERY',(SELECT tomorrow FROM params), 'HOTEL FOXTROT',  '8-12',  '8:00am-12:00pm',  CAST(NULL AS BOOL)),

    -- Expected to be SKIPPED by Python (and shown in the exception report):
    STRUCT('R-006',  'DELIVERY',(SELECT tomorrow FROM params), 'ECHO PARTNERS',  '8-12',  '8:00am-12:00pm',  FALSE),  -- blank email -> no_email
    STRUCT('R-009',  'DELIVERY',(SELECT tomorrow FROM params), 'MISTYPED EMAIL', '8-12',  '8:00am-12:00pm',  FALSE),  -- "foo@@bar" email -> invalid_email
    STRUCT('R-010',  'UNKNOWN', (SELECT tomorrow FROM params), 'MYSTERY STEP',   '8-12',  '8:00am-12:00pm',  FALSE),  -- step UNKNOWN -> no_template

    -- Expected to be filtered out by the view (never reach Python):
    STRUCT('S-005',  'DELIVERY',(SELECT tomorrow FROM params), 'SUBRENTAL HELP', '8-12',  '8:00am-12:00pm',  TRUE),   -- sub-rental
    STRUCT('R-008',  'DELIVERY',(SELECT today    FROM params), 'TODAY INC',      '8-12',  '8:00am-12:00pm',  FALSE)   -- today, not tomorrow
  ])
),

-- Fake transactions (gives the contact names and the Customer No for the email join)
test_transactions AS (
  SELECT * FROM UNNEST([
    STRUCT('R-001' AS contract_no, 'C001' AS customer_no, 'Alice Example'  AS ordered_by, 'Alice Example'  AS contact_name),
    STRUCT('R-002', 'C002', 'Bob Example',     'Bob Example'),
    STRUCT('R-003', 'C003', 'Charlie Example', 'Charlie Example'),
    STRUCT('R-004', 'C004', 'Dave Example',    'Dave Example'),
    STRUCT('R-006', 'C006', 'Echo Example',    'Echo Example'),
    STRUCT('R-007', 'C007', 'Hotel Example',   'Hotel Example'),
    STRUCT('R-009', 'C009', 'Mike Mistyped',   'Mike Mistyped'),
    STRUCT('R-010', 'C010', 'Nora Nostep',     'Nora Nostep'),
    STRUCT('S-005', 'C005', 'Sub Example',     'Sub Example'),
    STRUCT('R-008', 'C008', 'Today Example',   'Today Example')
  ])
),

-- Fake customers (emails, including the blank-email and double-@@ cases)
test_customers AS (
  SELECT * FROM UNNEST([
    STRUCT('C001' AS cnum, 'alice@test.local'               AS email),
    STRUCT('C002', 'bob@test.local'),
    STRUCT('C003', 'charlie@test.local'),
    STRUCT('C004', 'dave@test.local'),
    STRUCT('C006', ''),                                     -- blank email (Python SKIP: no_email)
    STRUCT('C007', 'hotel@test.local'),
    STRUCT('C009', 'info@@dannythomaspartyrentals.com'),    -- double @@ (Python SKIP: invalid_email)
    STRUCT('C010', 'nora@test.local'),                      -- fine email, but step is UNKNOWN
    STRUCT('C005', 'sub@test.local'),
    STRUCT('C008', 'today@test.local')
  ])
)

SELECT
  CONCAT('REMINDER|', d.contract_no, '|',
         FORMAT_DATE('%Y-%m-%d', d.delivery_date), '|',
         d.reminder_type)                         AS send_key,
  'reminders'                                     AS flow,
  d.contract_no,
  d.reminder_type                                 AS step,
  d.delivery_date                                 AS send_date,
  d.customer_name,
  d.window_code,
  d.eta_raw,
  CAST(NULL AS TIMESTAMP)                         AS file_modified_at,
  c.email                                         AS recipient_email,
  c.cnum                                          AS customer_no,
  t.ordered_by                                    AS OrderedBy,
  t.contact_name                                  AS Contact
FROM test_dispatch AS d
LEFT JOIN test_transactions AS t
  ON t.contract_no = d.contract_no
LEFT JOIN test_customers AS c
  ON c.cnum = t.customer_no
LEFT JOIN `danny-thomas-party-rentals-db.nima_email.send_log_latest` AS s
  ON s.send_key = CONCAT('REMINDER|', d.contract_no, '|',
                         FORMAT_DATE('%Y-%m-%d', d.delivery_date), '|',
                         d.reminder_type)
WHERE
  d.delivery_date   = (SELECT tomorrow FROM params)
  AND d.is_subrental IS NOT TRUE
  AND (s.status IS NULL OR s.status NOT IN ('SENT', 'PENDING'));
