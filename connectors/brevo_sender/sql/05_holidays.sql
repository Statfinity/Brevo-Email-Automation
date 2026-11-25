-- holidays: dates the business is closed.
-- Used by quote_followup_candidates to count business days from CreatedDate.
--
-- Source: client decision 24 Nov 2026. Includes US observed dates when a
-- federal holiday falls on a weekend (Independence Day 2026 = Fri Jul 3,
-- 2027 = Mon Jul 5).
--
-- The client is free to edit this table directly if a closure changes.

CREATE TABLE IF NOT EXISTS `danny-thomas-party-rentals-db.nima_email.holidays` (
  holiday_date DATE   NOT NULL,
  label        STRING NOT NULL,
  note         STRING
)
OPTIONS (
  description = "Closed business days. Used by business-day math in the quote view."
);

-- Fresh load. Safe to re-run: TRUNCATE + INSERT keeps the schema and replaces rows.
TRUNCATE TABLE `danny-thomas-party-rentals-db.nima_email.holidays`;

INSERT INTO `danny-thomas-party-rentals-db.nima_email.holidays` (holiday_date, label, note)
VALUES
  -- 2026
  (DATE '2026-01-19', 'MLK Day',                   NULL),
  (DATE '2026-02-16', "Presidents' Day",           NULL),
  (DATE '2026-05-25', 'Memorial Day',              NULL),
  (DATE '2026-07-03', 'Independence Day observed', 'Jul 4 falls on Saturday'),
  (DATE '2026-09-07', 'Labor Day',                 NULL),
  (DATE '2026-11-26', 'Thanksgiving',              NULL),
  (DATE '2026-11-27', 'Day after Thanksgiving',    NULL),
  (DATE '2026-12-22', 'Year-end closure',          'Closed Dec 22 to Jan 1'),
  (DATE '2026-12-23', 'Year-end closure',          NULL),
  (DATE '2026-12-24', 'Year-end closure',          NULL),
  (DATE '2026-12-25', 'Christmas Day',             NULL),
  (DATE '2026-12-26', 'Year-end closure',          NULL),
  (DATE '2026-12-27', 'Year-end closure',          NULL),
  (DATE '2026-12-28', 'Year-end closure',          NULL),
  (DATE '2026-12-29', 'Year-end closure',          NULL),
  (DATE '2026-12-30', 'Year-end closure',          NULL),
  (DATE '2026-12-31', 'Year-end closure',          NULL),
  -- 2027
  (DATE '2027-01-01', "New Year's Day",            NULL),
  (DATE '2027-01-18', 'MLK Day',                   NULL),
  (DATE '2027-02-15', "Presidents' Day",           NULL),
  (DATE '2027-05-31', 'Memorial Day',              NULL),
  (DATE '2027-07-05', 'Independence Day observed', 'Jul 4 falls on Sunday'),
  (DATE '2027-09-06', 'Labor Day',                 NULL),
  (DATE '2027-11-25', 'Thanksgiving',              NULL),
  (DATE '2027-11-26', 'Day after Thanksgiving',    NULL),
  (DATE '2027-12-22', 'Year-end closure',          'Closed Dec 22 to Jan 1'),
  (DATE '2027-12-23', 'Year-end closure',          NULL),
  (DATE '2027-12-24', 'Year-end closure',          NULL),
  (DATE '2027-12-25', 'Christmas Day',             NULL),
  (DATE '2027-12-26', 'Year-end closure',          NULL),
  (DATE '2027-12-27', 'Year-end closure',          NULL),
  (DATE '2027-12-28', 'Year-end closure',          NULL),
  (DATE '2027-12-29', 'Year-end closure',          NULL),
  (DATE '2027-12-30', 'Year-end closure',          NULL),
  (DATE '2027-12-31', 'Year-end closure',          NULL);
