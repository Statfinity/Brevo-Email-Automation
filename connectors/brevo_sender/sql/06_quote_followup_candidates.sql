-- quote_followup_candidates: open quotes whose age today is exactly 3, 7,
-- 14 or 30 BUSINESS days past CreatedDate. Business days = Mon-Fri,
-- excluding anything listed in nima_email.holidays.
--
-- Stops a quote from the sequence when:
--   - Stat is anything other than 'Q' / 'QJ' (closed, converted to
--     reservation, etc.)
--   - The event date (Out Date) has passed.
--
-- Rewritten (24 Nov 2026) to avoid a correlated subquery that referenced
-- the holidays table. BigQuery cannot de-correlate that pattern. Instead,
-- biz_days is a non-correlated CTE of all business days in a wide window;
-- the row-level count is a LEFT JOIN + GROUP BY.

CREATE OR REPLACE VIEW `danny-thomas-party-rentals-db.nima_email.quote_followup_candidates` AS
WITH
params AS (
  SELECT CURRENT_DATE('America/Los_Angeles') AS today
),

-- Business days (Mon-Fri, not a holiday) from 2026-01-01 to today.
-- Widened start allows business_days_elapsed up to ~30 even for older quotes.
biz_days AS (
  SELECT d AS biz_date
  FROM UNNEST(GENERATE_DATE_ARRAY(DATE '2026-01-01', (SELECT today FROM params))) AS d
  WHERE EXTRACT(DAYOFWEEK FROM d) NOT IN (1, 7)
    AND d NOT IN (
      SELECT holiday_date
      FROM `danny-thomas-party-rentals-db.nima_email.holidays`
    )
),

quotes AS (
  SELECT
    t.`Contract No`           AS quote_no,
    t.Stat                    AS stat,
    DATE(t.CreatedDate)       AS created_date,
    DATE(td.`Out Date`)       AS event_date,
    t.`Customer No`           AS customer_no,
    t.OrderedBy,
    t.Contact,
    t.`Trans_Sales Rep Name`  AS sales_rep_name,
    t.`Sales Rep-Trans`       AS sales_rep_id,
    t.Source                  AS source
  FROM `danny-thomas-party-rentals-db.POR.BI_CVW_Transactions` AS t
  LEFT JOIN `danny-thomas-party-rentals-db.POR.BI_CVW_TransactionData` AS td
    ON td.`Contract No` = t.`Contract No`
  WHERE t.Stat IN ('Q', 'QJ')
    AND DATE(t.CreatedDate) IS NOT NULL
),

with_business_days AS (
  SELECT
    q.quote_no,
    q.stat,
    q.created_date,
    q.event_date,
    q.customer_no,
    q.OrderedBy,
    q.Contact,
    q.sales_rep_name,
    q.sales_rep_id,
    q.source,
    COUNT(b.biz_date) AS business_days_elapsed
  FROM quotes q
  LEFT JOIN biz_days b
    ON b.biz_date > q.created_date
    -- b.biz_date <= today is already guaranteed by the biz_days CTE,
    -- so we don't repeat it here (BigQuery rejects correlated bounds
    -- in JOIN predicates).
  GROUP BY q.quote_no, q.stat, q.created_date, q.event_date, q.customer_no,
           q.OrderedBy, q.Contact, q.sales_rep_name, q.sales_rep_id, q.source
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
  'quotes'                        AS flow,
  e.quote_no                      AS contract_no,
  e.step,
  (SELECT today FROM params)      AS send_date,
  e.created_date,
  e.event_date,
  e.stat,
  e.source,
  e.sales_rep_name,
  e.sales_rep_id,
  e.OrderedBy,
  e.Contact,
  c.Email                         AS recipient_email,
  c.CNUM                          AS customer_no
FROM enriched e
LEFT JOIN `danny-thomas-party-rentals-db.POR.BI_CVW_Customers` AS c
  ON c.CNUM = e.customer_no
LEFT JOIN `danny-thomas-party-rentals-db.nima_email.send_log_latest` AS s
  ON s.send_key = e.send_key
WHERE
  e.event_date >= (SELECT today FROM params)
  AND (s.status IS NULL OR s.status NOT IN ('SENT', 'PENDING'));
