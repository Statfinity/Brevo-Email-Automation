# Brevo probe findings (draft)

Run at 2026-11-18 10:49 UTC. Read-only GET calls only. Nothing was sent or changed.

## Call results

| Call | Result |
| --- | --- |
| 01_account | 200 OK |
| 02_senders | 200 OK |
| 03_domains | 200 OK |
| 04_templates | 200 OK |
| 04b_inactive_templates | 200 OK |
| 06_blocked_contacts | 200 OK |
| 07_webhooks | none set up (Brevo returns 400 document_not_found) |
| 08_events | 200 OK |
| 05_template_details | 6 templates |

## 1. Account

- Company: Danny Thomas Party Rentals.com
- Plan: free, credits: 300 (sendLimit)

## 2. Senders

| Name | Email | Active |
| --- | --- | --- |
| Danny Thomas Party Rentals.com | Nima@dannythomaspartyrentals.com | True |
| dannythomaspartyrentals | marketing@dannythomaspartyrentals.com | True |

## 3. Domains

| Domain | Authenticated | Verified |
| --- | --- | --- |
| dannythomaspartyrentals.com | True | True |

## 4-5. Templates

Active templates: 6. Inactive templates: 0. Inactive templates must be activated by the client before we can send with them.

| ID | Name | Subject | Sender | Active | Variables |
| --- | --- | --- | --- | --- | --- |
| 6 | Quote follow-up day 30 | Should I keep your quote #{{ params.QuoteNumber }} open? | Nima@dannythomaspartyrentals.com | True | params.EventDate, params.FirstName, params.QuoteNumber, params.SalespersonEmail, params.SalespersonName |
| 5 | Quote follow-up day 14 | Can I help with your quote #{{ params.QuoteNumber }}? | Nima@dannythomaspartyrentals.com | True | params.FirstName, params.QuoteNumber, params.SalespersonEmail, params.SalespersonName |
| 4 | Quote follow-up day 7 | Reserve your rentals for {{ params.EventDate }} | Nima@dannythomaspartyrentals.com | True | params.EventDate, params.FirstName, params.SalespersonEmail, params.SalespersonName |
| 3 | Quote follow-up day 3 | Your quote #{{ params.QuoteNumber }} for {{ params.EventDate }} | Nima@dannythomaspartyrentals.com | True | params.EventDate, params.FirstName, params.QuoteNumber, params.SalespersonEmail, params.SalespersonName |
| 2 | Pick up template test | Pick Up Schedule – {{ params.Pickup_Date }} – Contract #{{ params.Contract_Number }}***Please secure equipment when not in use and always protect equipment from the weather to avoid charges for damaged rental items. Rental equipment cannot sit in the rain, on wet grass or in an area with active sprinklers or sprinkler runoff. Again, please secure and protect rental items from time of delivery to time of pick-up.*** | marketing@dannythomaspartyrentals.com | True | params.Contract_Number, params.ETA, params.Pickup_Date |
| 1 | Delivery Schedule template test | Delivery Schedule – {{ params.Delivery_Date }} – Contract# {{ params.Contract_Number }}***Please secure equipment when not in use and always protect equipment from the weather to avoid charges for damaged rental items. Rental equipment cannot sit in the rain, on wet grass or in an area with active sprinklers or sprinkler runoff. Again, please secure and protect rental items from time of delivery to time of pick-up.*** | marketing@dannythomaspartyrentals.com | True | params.Contract_Number, params.Delivery_Date, params.ETA |

## Mapping table (fill in by hand)

Match each email to a template from the list above. Do not guess: if no template clearly fits, leave it blank and add it to the gaps.

| Our email | Brevo template ID | Variables in template | BigQuery source |
| --- | --- | --- | --- |
| Delivery 8-12 |  |  |  |
| Delivery 10-2 |  |  |  |
| Delivery 1-5 |  |  |  |
| Delivery exact time |  |  |  |
| Pickup 8-12 |  |  |  |
| Pickup 10-2 |  |  |  |
| Pickup 1-5 |  |  |  |
| Pickup exact time |  |  |  |
| Quote day 3 |  |  |  |
| Quote day 7 |  |  |  |
| Quote day 14 |  |  |  |
| Quote day 30 |  |  |  |

## 6. Blocked contacts

- Count: 1
- hardBounce: 1
- (Addresses are in the saved file only. Keep them out of chat and tickets.)

## 7. Webhooks

- None set up.

## 8. Past transactional sends (last 30 days)

- Events returned: 50
- blocked: 1
- delivered: 8
- hardBounces: 1
- loadedByProxy: 5
- opened: 25
- requests: 10

## Gaps and questions for the client

- (add any email with no matching template)
- (add any template variable we cannot fill from BigQuery)
