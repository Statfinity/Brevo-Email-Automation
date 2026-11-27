-- quote_followup_candidates_test
--
-- Same shape and logic as quote_followup_candidates, but reads from inline
-- test data instead of the real POR tables.
--
-- Business-day math needs a fixed "today" so expected results stay stable.
-- pretend_today = 2026-11-27 (Fri, day after Thanksgiving — a holiday).
-- Business days leading to Nov 27, in order: Nov 25, 24, 23, 20, 19, 18, 17, 16, 13, ...
--
-- Calibrated CreatedDates:
--   D3  = Fri 2026-11-20
--   D7  = Mon 2026-11-16
--   D14 = Thu 2026-11-05
--   D30 = Wed 2026-10-14
--
-- Quote numbers prefixed with Q27- so send_keys don't collide with earlier
-- test-run SENT rows in send_log.
--
-- Expected row counts after Python processing:
--   SENT     : 5  (Q27-001, Q27-002, Q27-003, Q27-004, Q27-008)
--   SKIPPED  : 2  (Q27-009 invalid_email, Q27-010 no_email)

CREATE OR REPLACE VIEW `danny-thomas-party-rentals-db.nima_email.quote_followup_candidates_test` AS
WITH
params AS (
  SELECT DATE '2026-11-27' AS pretend_today
),

biz_days AS (
  SELECT d AS biz_date
  FROM UNNEST(GENERATE_DATE_ARRAY(DATE '2026-01-01', (SELECT pretend_today FROM params))) AS d
  WHERE EXTRACT(DAYOFWEEK FROM d) NOT IN (1, 7)
    AND d NOT IN (
      SELECT holiday_date
      FROM `danny-thomas-party-rentals-db.nima_email.holidays`
    )
),

test_quotes AS (
  SELECT * FROM UNNEST([
    STRUCT('Q27-001' AS quote_no, 'Q'  AS stat, DATE '2026-11-20' AS created_date, DATE '2026-12-15' AS event_date,
           'K001' AS customer_no, 'Dan Qexample'   AS ordered_by, 'Dan Qexample'   AS contact_name,
           'Nima' AS sales_rep_name, 1 AS sales_rep_id, 'Elite' AS source),
    STRUCT('Q27-002', 'QJ', DATE '2026-11-16', DATE '2026-12-18', 'K002', 'Eva Qtwo',     'Eva Qtwo',     'Katie',  2, 'Website'),
    STRUCT('Q27-003', 'Q',  DATE '2026-11-05', DATE '2026-12-20', 'K003', 'Frank Qthree', 'Frank Qthree', 'Erica',  3, 'Elite'),
    STRUCT('Q27-004', 'Q',  DATE '2026-10-14', DATE '2027-01-10', 'K004', 'Grace Qfour',  'Grace Qfour',  'Cammy',  4, 'Elite'),
    STRUCT('Q27-005', 'Q',  DATE '2026-11-18', DATE '2026-12-15', 'K005', 'Henry Qfive',  'Henry Qfive',  'Nima',   1, 'Elite'),
    STRUCT('Q27-006', 'QC', DATE '2026-11-20', DATE '2026-12-15', 'K006', 'Ivy Qsix',     'Ivy Qsix',     'Nima',   1, 'Elite'),
    STRUCT('Q27-007', 'Q',  DATE '2026-11-20', DATE '2026-11-01', 'K007', 'Jack Qseven',  'Jack Qseven',  'Nima',   1, 'Elite'),
    STRUCT('Q27-008', 'Q',  DATE '2026-11-20', DATE '2026-12-15', 'K008', 'Kate Qeight',  'Kate Qeight',  CAST(NULL AS STRING), CAST(NULL AS INT64), 'Website'),
    -- New failure cases for the exception report demo:
    STRUCT('Q27-009', 'Q',  DATE '2026-11-20', DATE '2026-12-15', 'K009', 'Liam Qnine',   'Liam Qnine',   'Simone', 5, 'Elite'),   -- email will be @@
    STRUCT('Q27-010', 'Q',  DATE '2026-11-20', DATE '2026-12-15', 'K010', 'Maya Qten',    'Maya Qten',    'Katie',  2, 'Website')  -- email will be blank
  ])
),

test_customers AS (
  SELECT * FROM UNNEST([
    STRUCT('K001' AS cnum, 'dan@test.local'   AS email),
    STRUCT('K002', 'eva@test.local'),
    STRUCT('K003', 'frank@test.local'),
    STRUCT('K004', 'grace@test.local'),
    STRUCT('K005', 'henry@test.local'),
    STRUCT('K006', 'ivy@test.local'),
    STRUCT('K007', 'jack@test.local'),
    STRUCT('K008', 'kate@test.local'),
    STRUCT('K009', 'sales@@bigclient.com'),                    -- double @@ (Python SKIP: invalid_email)
    STRUCT('K010', '')                                         -- blank email (Python SKIP: no_email)
  ])
),

with_business_days AS (
  SELECT
    q.quote_no,
    q.stat,
    q.created_date,
    q.event_date,
    q.customer_no,
    q.ordered_by,
    q.contact_name,
    q.sales_rep_name,
    q.sales_rep_id,
    q.source,
    COUNT(b.biz_date) AS business_days_elapsed
  FROM test_quotes q
  LEFT JOIN biz_days b
    ON b.biz_date > q.created_date
    -- b.biz_date <= pretend_today is already guaranteed by the biz_days CTE,
    -- so we don't repeat it here (BigQuery rejects correlated bounds
    -- in JOIN predicates).
  WHERE q.stat IN ('Q', 'QJ')   -- open quotes only (production filters in its `quotes` CTE)
  GROUP BY q.quote_no, q.stat, q.created_date, q.event_date, q.customer_no,
           q.ordered_by, q.contact_name, q.sales_rep_name, q.sales_rep_id, q.source
),

enriched AS (
  SELECT
    CONCAT('QUOTE|', q.quote_no, '|D', CAST(q.business_days_elapsed AS STRING)) AS send_key,
    CONCAT('D', CAST(q.business_days_elapsed AS STRING))                        AS step,
    q.*
  FROM with_business_days q
  WHERE q.business_days_elapsed IN (3, 7, 14, 30)
)

SELECT
  e.send_key,
  'quotes'                            AS flow,
  e.quote_no                          AS contract_no,
  e.step,
  (SELECT pretend_today FROM params)  AS send_date,
  e.created_date,
  e.event_date,
  e.stat,
  e.source,
  e.sales_rep_name,
  e.sales_rep_id,
  e.ordered_by                        AS OrderedBy,
  e.contact_name                      AS Contact,
  c.email                             AS recipient_email,
  c.cnum                              AS customer_no
FROM enriched e
LEFT JOIN test_customers AS c
  ON c.cnum = e.customer_no
LEFT JOIN `danny-thomas-party-rentals-db.nima_email.send_log_latest` AS s
  ON s.send_key = e.send_key
WHERE
  e.event_date >= (SELECT pretend_today FROM params)
  AND (s.status IS NULL OR s.status NOT IN ('SENT', 'PENDING'));
