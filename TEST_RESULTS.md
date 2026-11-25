# Test results

Status of each stage from the handoff's test plan (section "Test plan and go-live").
Last updated: 2026-11-25.

## Phase 1 — Brevo account check (read-only)

| # | Call | Status | Notes |
|---|---|---|---|
| 1 | `GET /account` | PASS | Plan, credits and company name recorded. |
| 2 | `GET /senders` | PASS | Active senders: `Nima@`, `marketing@`, `info@` (added 24 Nov 2026). |
| 3 | `GET /senders/domains` | PASS | `dannythomaspartyrentals.com` authenticated (SPF, DKIM, DMARC). |
| 4 | `GET /smtp/templates` | PASS | 6 templates mapped in `templates.json`. |
| 5 | `GET /smtp/templates/{id}` | PASS | `{{ params.X }}` variables recorded per template. |
| 6 | `GET /smtp/blockedContacts` | PASS | Count and reasons recorded. |
| 7 | `GET /webhooks?type=transactional` | PASS | No webhooks set up (clean). |
| 8 | `GET /smtp/statistics/events` | PASS | Baseline transactional send history recorded. |

Findings note: `findings_draft.md`.

## Phase 2 — safe test sends

| # | Step | Status | Notes |
|---|---|---|---|
| 2.1 | `POST /smtp/template/preview` | BLOCKED | Brevo returns "Contact not found". Covered by 2.3. |
| 2.2 | Sandbox send (`X-Sib-Sandbox: drop`) | PASS | All 6 templates: 201 + `messageId`, no email arrived. |
| 2.3 | Real send to our own inbox (no sandbox) | PASS | All 6 arrived, every variable filled in, sender correct. |
| 2.4 | Gmail / Outlook / phone render check | PASS | Gmail desktop + mobile, Outlook Focused (no warning banner). |
| 2.5 | Idempotency (same key twice) | PASS | Brevo rejects the 2nd (`duplicate_parameter`). Only 1 email arrives. |
| 2.6 | `GET /smtp/statistics/events?messageId=...` | PASS | Brevo logs show sent, delivered and opened for the 2.3 sends. |

### Template-edit re-test (2026-11-20)

After updating Templates 1 and 2 to handle both window and exact-time ETAs via a single conditional, `live_test_send.py 1 2` was re-run:

| Template | ETA variant | Status |
|---|---|---|
| 1 Delivery | Window (`8am – 12pm`) | PASS |
| 1 Delivery | Exact (`9am`) | PASS |
| 2 Pickup | Window (`8am – 12pm`) | PASS |
| 2 Pickup | Exact (`9am`) | PASS |

## BigQuery build

| Object | Status | Notes |
|---|---|---|
| `nima_email` dataset | DEPLOYED | Location US. |
| `send_log` table | DEPLOYED | Append-only, partitioned by `DATE(logged_at)`. |
| `send_log_latest` view | DEPLOYED | Most recent status per `send_key`. |
| `reminder_candidates` view | DEPLOYED, VERIFIED | Verified against historical data (2026-11-05). `is_subrental` filter updated 24 Nov to handle NULL. |
| `holidays` table | DEPLOYED | 35 rows loaded for 2026 + 2027 (24 Nov 2026). |
| `quote_followup_candidates` view | DEPLOYED | Rewritten 24 Nov to avoid a correlated-subquery error in BigQuery (used `biz_days` CTE + LEFT JOIN + GROUP BY). Production verification pending real quote data. |
| `reminder_candidates_test` view | DEPLOYED, VERIFIED | 6 rows as expected. |
| `quote_followup_candidates_test` view | DEPLOYED, VERIFIED | 5 rows as expected. Same rewrite as production. |

## Stages A–F (brevo-sender Cloud Function build)

From the handoff's test-plan table.

| Stage | Settings | Status | Notes |
|---|---|---|---|
| A. Unit tests | Fake Brevo client, no network | **PASS** | 138 tests across 7 modules (formatters, config, brevo_client, candidates, send_log, main). |
| Pre-B/D. Code pipeline end-to-end check | `USE_TEST_VIEWS=true` | **PASS** | Not a handoff stage; a prerequisite we added so the code is validated before real data arrives. Both flows exercised against the `*_test` views on 25 Nov 2026 — DRY_RUN and real-send paths both worked. 10 emails arrived at `dev.statfinity@gmail.com`. Verified: ETA window/exact variants, FirstName, EventDate format, rep signature + reply-to for 4 active-rep quotes, info@ fallback for no-rep quote, reminder reply-to = info@, R-006 blank email correctly SKIPPED as `no_email`. |
| B. Dry run on real data | `DRY_RUN=true` | **NOT STARTED** | Blocked on fresh dispatch grid data. Production views currently return 0 rows (last grid ingest 2026-11-06, data stops 2026-11-08). Needs Jose's grid ingest to resume so "tomorrow's" rows exist in `dispatch_log_current`. |
| C. Sandbox | `DRY_RUN=false`, sandbox header, `TEST_RECIPIENT` set | NOT STARTED | Already covered in Phase 2.2 via the old `sandbox_test.py`. Can be re-run via `brevo-sender --sandbox` if required. |
| D. Internal live | `DRY_RUN=false`, `TEST_RECIPIENT` set | **NOT STARTED** | Handoff definition: "1 full day of real candidates arrives in the test inbox." Blocked on the same fresh dispatch grid data as Stage B. Code path proven in the pre-B/D check above. |
| E. Pilot | Real recipients, 5–10 contracts picked by client | NOT STARTED | Needs: Cloud Function deployment, client-approved pilot list from Nima. |
| F. Live | All candidates | NOT STARTED | Needs: Nima's written sign-off after pilot. |

