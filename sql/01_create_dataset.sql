-- Create the new dataset for the Brevo email automation.
-- Location US, matching the existing project datasets.

CREATE SCHEMA IF NOT EXISTS `danny-thomas-party-rentals-db.nima_email`
OPTIONS (
  location = 'US',
  description = "Brevo email automation: sent-emails log and daily candidate views."
);
